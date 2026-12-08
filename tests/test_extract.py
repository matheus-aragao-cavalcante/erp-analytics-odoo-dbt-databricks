import operator as operator_module
from datetime import datetime
from decimal import Decimal
from unittest.mock import Mock

import pyarrow.parquet as pq
import pytest

from ingestion.extract import (
    LocationLookup,
    extract,
    keyset_domain,
    pages,
    validate_fields,
    window_floor,
)
from ingestion.landing import LocalLanding
from ingestion.schemas import INVOICE_TYPES, TABLES
from ingestion.state import Cursor, Watermarks


def order(record_id, write_date, *, amount=10.31):
    return {
        "id": record_id,
        "name": f"S{record_id}",
        "partner_id": [233, "Deco Addict"],
        "warehouse_id": [1, "Main DC"],
        "currency_id": [1, "BRL"],
        "state": "sale",
        "locked": False,
        "invoice_status": "to invoice",
        "commitment_date": False,
        "date_order": "2026-11-23 12:34:00",
        "create_date": "2026-11-23 12:34:00",
        "write_date": write_date,
        "amount_untaxed": amount,
        "amount_tax": 0.0,
        "amount_total": amount,
    }


@pytest.fixture
def client():
    api = Mock()
    api.fields_get.side_effect = lambda model, fields: {
        field.source: {"type": field.odoo_type or "char"}
        for field in TABLES[model.replace(".", "_")].source_fields(20)
        if field.source in fields
    }
    return api


class FakeOdoo:
    """In-memory Odoo that keeps microsecond write_dates but returns whole seconds.

    Domains are evaluated against the full-precision values and results honour the
    requested order, mirroring how the ORM sorts on hidden microseconds.
    """

    def __init__(self, model: str = "sale.order"):
        self.model = model
        self.records: dict[int, dict] = {}
        self.calls: list[tuple] = []

    def put(self, record_id: int, written: datetime, *, amount: float = 10.31) -> None:
        self.records[record_id] = {**order(record_id, None, amount=amount), "write_date": written}

    def fields_get(self, model, fields):
        return {
            field.source: {"type": field.odoo_type or "char"}
            for field in TABLES[model.replace(".", "_")].source_fields(20)
            if field.source in fields
        }

    def _leaf(self, record: dict, clause: list) -> bool:
        name, operator, value = clause
        actual = record[name]
        if name == "write_date":
            value = datetime.fromisoformat(value)
        compare = {
            "=": operator_module.eq,
            ">": operator_module.gt,
            ">=": operator_module.ge,
            "<": operator_module.lt,
            "in": lambda left, right: left in right,
        }[operator]
        return compare(actual, value)

    def _matches(self, record: dict, domain: list) -> bool:
        def evaluate(position: int) -> tuple[bool, int]:
            token = domain[position]
            if token in ("&", "|"):
                left, after_left = evaluate(position + 1)
                right, after_right = evaluate(after_left)
                return (left and right) if token == "&" else (left or right), after_right
            return self._leaf(record, token), position + 1

        if not domain:
            return True
        # Odoo joins any remaining top-level terms with an implicit AND.
        position, result = 0, True
        while position < len(domain):
            value, position = evaluate(position)
            result = result and value
        return result

    def search_read(self, model, domain, fields, order_by, limit, offset):
        assert model == self.model
        self.calls.append((domain, order_by, limit, offset))
        rows = [row for row in self.records.values() if self._matches(row, domain)]
        for term in reversed([part.split() for part in order_by.split(",")]):
            rows.sort(key=lambda row, name=term[0]: row[name], reverse=term[1] == "desc")
        page = rows[offset : offset + limit]
        return [
            {
                **{name: row[name] for name in fields},
                "write_date": row["write_date"].strftime("%Y-%m-%d %H:%M:%S"),
            }
            for row in page
        ]


def test_fake_odoo_reproduces_the_subsecond_tie_that_broke_write_date_keysets():
    api = FakeOdoo()
    api.put(3, datetime(2026, 11, 23, 13, 34, 54, 900_000))
    api.put(4, datetime(2026, 11, 23, 13, 34, 54, 100_000))
    rows = api.search_read("sale.order", [], ["id"], "write_date asc, id asc", 10, 0)
    # Both rows report the same second, yet the higher id comes first.
    assert [(row["id"], row["write_date"]) for row in rows] == [
        (4, "2026-11-23 13:34:54"),
        (3, "2026-11-23 13:34:54"),
    ]


def test_pages_on_id_land_every_row_once_across_subsecond_ties(monkeypatch):
    monkeypatch.setattr("ingestion.extract.PAGE_SIZE", 2)
    api = FakeOdoo()
    second = datetime(2026, 11, 23, 13, 34, 54)
    # id 3 is written after id 4 within the same second: a (write_date, id) keyset fails here.
    api.put(1, datetime(2026, 11, 23, 13, 30, 0, 250_000))
    api.put(2, second.replace(microsecond=500_000))
    api.put(3, second.replace(microsecond=900_000))
    api.put(4, second.replace(microsecond=100_000))
    api.put(5, datetime(2026, 11, 23, 13, 35, 1))
    landed = [[row["id"] for row in page] for page in pages(api, TABLES["sale_order"], 20, None)]
    assert landed == [[1, 2], [3, 4], [5]]
    assert [call[0] for call in api.calls] == [
        [["id", ">", 0]],
        [["id", ">", 2]],
        [["id", ">", 4]],
    ]
    assert {call[1:] for call in api.calls} == {("id asc", 2, 0)}


def test_incremental_window_rereads_overlap_and_catches_later_updates(tmp_path, monkeypatch):
    monkeypatch.setattr("ingestion.extract.PAGE_SIZE", 2)
    state = Watermarks(tmp_path / "state.json")
    landing = LocalLanding(tmp_path / "landing")
    spec = TABLES["sale_order"]
    api = FakeOdoo()
    api.put(1, datetime(2026, 11, 23, 12, 0, 0, 10))
    api.put(2, datetime(2026, 11, 23, 13, 34, 54, 900_000))
    api.put(3, datetime(2026, 11, 23, 13, 34, 54, 100_000))
    first_id, first = extract(api, landing, state, version=20, tables=(spec,))
    assert first == {spec.name: 3}
    # The watermark keeps the whole-second write_date Odoo returned and a row carrying it.
    assert state.read() == {spec.name: Cursor(datetime(2026, 11, 23, 13, 34, 54), 3)}

    # After the first run: id 1 changes and a new record appears.
    api.put(1, datetime(2026, 11, 23, 13, 40, 2, 300_000), amount=99.99)
    api.put(4, datetime(2026, 11, 23, 13, 38, 0, 700_000))
    api.calls.clear()
    second_id, second = extract(api, landing, state, version=20, tables=(spec,))
    floor = ["write_date", ">=", "2026-11-23 13:24:54"]
    assert [call[0] for call in api.calls] == [
        ["&", floor, ["id", ">", 0]],
        ["&", floor, ["id", ">", 2]],
        ["&", floor, ["id", ">", 4]],
    ]
    assert second == {spec.name: 4}
    assert state.read() == {spec.name: Cursor(datetime(2026, 11, 23, 13, 40, 2), 1)}
    rows = pq.read_table(landing.files(second_id)).to_pylist()
    assert sorted(row["id"] for row in rows) == [1, 2, 3, 4]
    assert {row["id"]: row["amount_total"] for row in rows}[1] == Decimal("99.99")
    landed_ids = [row["id"] for row in pq.read_table(landing.files()).to_pylist()]
    assert sorted(landed_ids) == [1, 1, 2, 2, 3, 3, 4]


def test_static_filters_remain_scoped_to_the_window_and_keyset():
    spec = TABLES["account_move_line"]
    assert keyset_domain(spec, datetime(2026, 11, 23), 42) == [
        "&",
        "&",
        "&",
        ["display_type", "=", "product"],
        ["move_id.move_type", "in", INVOICE_TYPES],
        ["write_date", ">=", "2026-11-23 00:00:00"],
        ["id", ">", 42],
    ]
    assert keyset_domain(spec, None, 0) == [
        "&",
        "&",
        ["display_type", "=", "product"],
        ["move_id.move_type", "in", INVOICE_TYPES],
        ["id", ">", 0],
    ]


def test_window_floor_truncates_to_whole_seconds():
    previous = Cursor(datetime(2026, 11, 23, 13, 43, 0, 999_999), 50)
    assert window_floor(previous) == datetime(2026, 11, 23, 13, 33)
    assert window_floor(None) is None


def test_limit_caps_rows_across_pages(monkeypatch):
    monkeypatch.setattr("ingestion.extract.PAGE_SIZE", 2)
    api = FakeOdoo()
    for record_id in range(1, 6):
        api.put(record_id, datetime(2026, 11, 23, 13, 0, record_id))
    landed = [
        [row["id"] for row in page] for page in pages(api, TABLES["sale_order"], 20, None, limit=3)
    ]
    assert landed == [[1, 2], [3]]
    assert [call[2] for call in api.calls] == [2, 1]


def test_bad_ordering_is_rejected(client):
    written = "2026-11-23 13:34:54"
    client.search_read.return_value = [order(2, written), order(1, written)]
    with pytest.raises(ValueError, match="did not strictly advance"):
        list(pages(client, TABLES["sale_order"], 20, None))


def test_extract_lands_overlap_and_updates_watermarks_only_after_success(client, tmp_path):
    state = Watermarks(tmp_path / "state.json")
    landing = LocalLanding(tmp_path / "landing")
    spec = TABLES["sale_order"]
    written = "2026-11-23 13:34:54"
    changed = "2026-11-23 13:37:19"
    client.search_read.side_effect = [
        [order(7, written), order(9, written)],
        [order(7, changed, amount=20.62), order(9, written)],
    ]
    first_id, first = extract(client, landing, state, version=20, tables=(spec,))
    second_id, second = extract(client, landing, state, version=20, tables=(spec,))
    assert first == second == {spec.name: 2}
    assert first_id != second_id
    assert state.read() == {spec.name: Cursor(datetime.fromisoformat(changed), 7)}
    latest = {}
    records = pq.read_table(landing.files()).to_pylist()
    assert len(records) == 4
    for row in sorted(records, key=lambda row: (row["write_date"], row["_extracted_at"])):
        latest[row["id"]] = row
    assert latest[7]["amount_total"] == Decimal("20.62")
    assert latest[9]["_batch_id"] == second_id
    assert latest[7]["partner_id"] == 233
    assert latest[7]["partner_name"] == "Deco Addict"
    assert latest[7]["locked"] is False
    assert latest[7]["commitment_date"] is None

    before_failure = state.read()
    client.search_read.side_effect = [[order(7, "2026-11-23 13:45:00")]]
    broken_landing = Mock()

    def fail_after_fetch(table, batch_id, batches):
        assert sum(batch.num_rows for batch in batches) == 1
        raise OSError("disk full")

    broken_landing.write_batches.side_effect = fail_after_fetch
    with pytest.raises(OSError, match="disk full"):
        extract(client, broken_landing, state, version=20, tables=(spec,))
    assert state.read() == before_failure


def test_fields_get_fails_before_any_search(client):
    client.fields_get.side_effect = None
    client.fields_get.return_value = {"id": {"type": "integer"}}
    with pytest.raises(ValueError, match="field map/version mismatch.*uom_id"):
        validate_fields(client, (TABLES["purchase_order_line"],), 20)
    client.search_read.assert_not_called()


def test_location_usage_and_warehouse_inheritance(client):
    client.search_read.side_effect = [
        [
            {"id": 1, "usage": "view", "location_id": False},
            {"id": 2, "usage": "internal", "location_id": [1, "WH"]},
            {"id": 3, "usage": "internal", "location_id": [2, "WH/Stock"]},
            {"id": 4, "usage": "customer", "location_id": False},
        ],
        [{"id": 1, "name": "My Warehouse", "view_location_id": [1, "WH"]}],
    ]
    lookup = LocationLookup(client)
    row = {"location_id": 3, "location_dest_id": 4}
    lookup.enrich(row)
    assert row["location_usage"] == "internal"
    assert row["location_warehouse_id"] == 1
    assert row["location_warehouse_name"] == "My Warehouse"
    assert row["location_dest_usage"] == "customer"
    assert row["location_dest_warehouse_id"] is None
