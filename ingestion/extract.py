"""Stream Odoo keyset pages to Parquet and advance state after local publication.

Incremental runs filter on ``write_date`` but paginate on ``id``. Odoo stores
``write_date`` with microseconds (the transaction timestamp), while ``search_read``
returns whole seconds, so a ``(write_date, id)`` keyset cannot advance strictly:
rows written in the same second sort by hidden microseconds. ``id`` is unique and
returned exactly, so it is the page cursor; ``write_date`` only bounds the window.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pyarrow as pa

from .landing import LocalLanding
from .odoo_client import OdooClient, OdooError
from .schemas import TABLES, Field, Table, arrow_batch
from .state import Cursor, Watermarks
from .values import timestamp

PAGE_SIZE = 500
OVERLAP = timedelta(minutes=10)
ORDER = "id asc"
LOCATION_FIELDS = {"id": "integer", "usage": "selection", "location_id": "many2one"}
WAREHOUSE_FIELDS = {"id": "integer", "name": "char", "view_location_id": "many2one"}


@dataclass
class ExtractionProgress:
    """Observations from a single extraction, including partial results on failure."""

    stage: str = "field validation"
    models_attempted: list[str] = field(default_factory=list)
    landed_rows: dict[str, int] = field(default_factory=dict)


def _expected(fields: Sequence[Field]) -> dict[str, str | None]:
    return {field.source: field.odoo_type for field in fields}


def _validate_fields(
    client: OdooClient,
    model: str,
    expected: dict[str, str | None],
    progress: ExtractionProgress | None,
) -> None:
    if progress is not None:
        progress.stage = f"field validation for {model}"
        progress.models_attempted.append(model)
    try:
        actual = client.fields_get(model, list(expected))
    except OdooError as exc:
        if exc.status != 404:
            raise
        raise ValueError(
            f"field map/version mismatch: {model} unavailable; check installed Odoo apps"
        ) from exc
    mismatches = [
        name
        for name, kind in expected.items()
        if name not in actual or (kind is not None and actual[name].get("type") != kind)
    ]
    if mismatches:
        raise ValueError(f"field map/version mismatch: {model}: {', '.join(mismatches)}")


def validate_fields(
    client: OdooClient,
    tables: Sequence[Table],
    version: int,
    progress: ExtractionProgress | None = None,
) -> None:
    for spec in tables:
        _validate_fields(client, spec.model, _expected(spec.source_fields(version)), progress)
    if any(spec.model == "stock.move" for spec in tables):
        _validate_fields(client, "stock.location", LOCATION_FIELDS, progress)
        _validate_fields(client, "stock.warehouse", WAREHOUSE_FIELDS, progress)


def _cursor(row: dict) -> Cursor:
    position = Cursor(timestamp(row["write_date"]), row["id"])
    if position.id < 1:
        raise ValueError("Odoo returned a nonpositive record ID")
    return position


def window_floor(previous: Cursor | None) -> datetime | None:
    """Lower write_date bound for an incremental run, truncated to whole seconds.

    Only the watermark's write_date matters; its id merely records a row carrying it.
    """
    if previous is None:
        return None
    return (previous.write_date - OVERLAP).replace(microsecond=0)


def keyset_domain(spec: Table, floor: datetime | None, last_id: int) -> list:
    clauses = [list(clause) for clause in spec.domain]
    if floor is not None:
        clauses.append(["write_date", ">=", floor.isoformat(sep=" ", timespec="seconds")])
    clauses.append(["id", ">", last_id])
    # Prefix the conjunction explicitly so static filters, the window, and the keyset share a scope.
    return [*(["&"] * (len(clauses) - 1)), *clauses]


def pages(
    client: OdooClient,
    spec: Table,
    version: int,
    previous: Cursor | None,
    *,
    limit: int | None = None,
) -> Iterator[list[dict]]:
    # Rows updated while this run pages past their id get a write_date newer than the
    # watermark minus OVERLAP, so the next run's ten-minute overlap window rereads them.
    floor = window_floor(previous)
    last_id = 0
    fields = [field.source for field in spec.source_fields(version)]
    remaining = limit
    while remaining is None or remaining > 0:
        size = PAGE_SIZE if remaining is None else min(PAGE_SIZE, remaining)
        page = client.search_read(
            spec.model, keyset_domain(spec, floor, last_id), fields, ORDER, size, 0
        )
        if len(page) > size:
            raise ValueError(f"{spec.model}: page exceeds the requested limit")
        for row in page:
            position = _cursor(row)
            if position.id <= last_id:
                raise ValueError(f"{spec.model}: Odoo keyset did not strictly advance")
            last_id = position.id
        if page:
            yield page
        if len(page) < size:
            break
        if remaining is not None:
            remaining -= len(page)


def _read_lookup(client: OdooClient, model: str, fields: list[str]) -> Iterator[dict]:
    last = 0
    while True:
        rows = client.search_read(model, [["id", ">", last]], fields, "id asc", PAGE_SIZE, 0)
        for row in rows:
            if type(row["id"]) is not int or row["id"] <= last:
                raise ValueError(f"{model}: lookup keyset did not strictly advance")
            last = row["id"]
            yield row
        if len(rows) < PAGE_SIZE:
            return


class LocationLookup:
    def __init__(self, client: OdooClient):
        self.locations = {
            row["id"]: row for row in _read_lookup(client, "stock.location", list(LOCATION_FIELDS))
        }
        self.warehouse_roots = {}
        for row in _read_lookup(client, "stock.warehouse", list(WAREHOUSE_FIELDS)):
            if view_location := row["view_location_id"]:
                name = row["name"]
                self.warehouse_roots[view_location[0]] = (
                    row["id"],
                    None if name is False else name,
                )

    def warehouse(self, location_id: int) -> tuple[int | None, str | None]:
        visited = set()
        while location_id in self.locations:
            if location_id in visited:
                raise ValueError("Odoo stock.location hierarchy contains a cycle")
            if location_id in self.warehouse_roots:
                return self.warehouse_roots[location_id]
            visited.add(location_id)
            parent = self.locations[location_id]["location_id"]
            if not parent:
                break
            location_id = parent[0]
        return None, None

    def enrich(self, row: dict) -> None:
        for prefix in ("location", "location_dest"):
            location_id = row[f"{prefix}_id"]
            location = self.locations.get(location_id, {})
            warehouse = self.warehouse(location_id)
            row[f"{prefix}_usage"] = location.get("usage") or None
            row[f"{prefix}_warehouse_id"], row[f"{prefix}_warehouse_name"] = warehouse


def extract(
    client: OdooClient,
    landing: LocalLanding,
    state: Watermarks | None,
    *,
    version: int,
    tables: Sequence[Table] = tuple(TABLES.values()),
    limit: int | None = None,
    progress: ExtractionProgress | None = None,
) -> tuple[str, dict[str, int]]:
    if limit is not None and (limit < 1 or state is not None):
        raise ValueError("Limited extraction requires a positive limit and no persisted state")
    progress = progress if progress is not None else ExtractionProgress()
    if state is None:
        return _extract(client, landing, None, version, tables, limit, progress)
    with state.lock():
        return _extract(client, landing, state, version, tables, limit, progress)


def _extract(
    client, landing, state, version, tables, limit, progress
) -> tuple[str, dict[str, int]]:
    validate_fields(client, tables, version, progress)
    extracted_at = datetime.now(UTC).replace(tzinfo=None)
    batch_id = f"{extracted_at:%Y%m%dT%H%M%S%fZ}-{uuid4().hex}"
    watermarks = state.read() if state else {}
    for spec in tables:
        progress.stage = f"extraction for {spec.model}"
        previous = high_water = watermarks.get(spec.name)
        count = 0
        lookup = LocationLookup(client) if spec.model == "stock.move" else None

        def arrow_pages() -> Iterator[pa.Table]:
            nonlocal high_water, count
            for page in pages(client, spec, version, previous, limit=limit):
                normalized = [spec.normalize(row, version) for row in page]
                if lookup:
                    for row in normalized:
                        lookup.enrich(row)
                count += len(page)
                # Pages follow id order, so the watermark is the latest write_date seen
                # anywhere on the page, paired with the id of a row carrying it.
                page_max = max(_cursor(row) for row in page)
                high_water = max(high_water, page_max) if high_water else page_max
                yield arrow_batch(spec.name, normalized, extracted_at, batch_id)

        landing.write_batches(spec.name, batch_id, arrow_pages())
        progress.landed_rows[spec.name] = count
        if state and high_water is not None and high_water != previous:
            watermarks[spec.name] = high_water
            state.write(watermarks)
    return batch_id, progress.landed_rows
