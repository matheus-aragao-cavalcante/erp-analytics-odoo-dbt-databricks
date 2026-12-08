from datetime import datetime
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ingestion.landing import LocalLanding, VolumeLanding
from ingestion.schemas import MONEY, SCHEMAS, TABLES, arrow_batch


@pytest.mark.parametrize(
    ("version", "sale", "purchase", "stock"),
    [
        (17, "product_uom", "product_uom", "product_uom"),
        (18, "product_uom", "product_uom", "product_uom"),
        (19, "product_uom_id", "product_uom_id", "product_uom"),
        (20, "product_uom_id", "uom_id", "uom_id"),
    ],
)
def test_version_specific_uom_fields_use_one_canonical_schema(version, sale, purchase, stock):
    for table, expected in zip(
        ("sale_order_line", "purchase_order_line", "stock_move"),
        (sale, purchase, stock),
        strict=True,
    ):
        spec = TABLES[table]
        (field,) = [
            field for field in spec.source_fields(version) if field.columns[0].name == "uom_id"
        ]
        assert field.source == expected
        assert field.normalize({expected: [1, "Units"]}) == {"uom_id": 1, "uom_name": "Units"}


def test_odoo_17_normalizes_legacy_storable_and_locked_without_rewriting_raw_states():
    product = TABLES["product_product"]
    row = dict.fromkeys((field.source for field in product.source_fields(17)), False)
    row.update(id=23, write_date="2026-11-23 13:34:54", type="product", active=False)
    assert "is_storable" not in row
    assert product.normalize(row, 17)["is_storable"] is True
    assert product.normalize(row, 17)["active"] is False

    purchase = TABLES["purchase_order"]
    row = dict.fromkeys((field.source for field in purchase.source_fields(17)), False)
    row.update(id=12, write_date="2026-11-23 13:34:54", state="done")
    assert purchase.normalize(row, 17)["locked"] is True
    assert purchase.normalize(row, 17)["state"] == "done"


def test_stock_move_preserves_purchase_line_id_with_false_display_name():
    spec = TABLES["stock_move"]
    raw = {
        "id": 105,
        "create_date": "2026-11-23 13:34:54",
        "write_date": "2026-11-23 13:34:54",
        "product_id": [12, "Storage Box"],
        "uom_id": [1, "Units"],
        "location_id": [4, "Vendors"],
        "location_dest_id": [8, "WH/Stock"],
        "sale_line_id": False,
        "purchase_line_id": [42, False],
        "origin": "P00007",
        "state": "done",
        "date": "2026-11-23 13:34:54",
        "date_deadline": False,
        "quantity": 3.0,
        "product_uom_qty": 3.0,
        "product_qty": 3.0,
    }
    batch = arrow_batch(spec.name, [spec.normalize(raw, 20)], datetime(2026, 12, 1), "test")
    assert batch.column("purchase_line_id").to_pylist() == [42]
    assert batch.column("purchase_line_name").to_pylist() == [None]
    assert batch.column("sale_line_id").to_pylist() == [None]


def test_parquet_types_and_immutable_local_names(tmp_path):
    spec = TABLES["sale_order"]
    raw = dict.fromkeys((field.source for field in spec.source_fields(20)), False)
    raw.update(
        id=1,
        write_date="2026-11-23 10:34:54-03:00",
        amount_total=9.995,
        amount_tax=0.0,
        partner_id=[8, "A customer"],
    )
    row = spec.normalize(raw, 20)
    assert row["write_date"] == datetime(2026, 11, 23, 13, 34, 54)
    assert row["amount_total"] == Decimal("10.00")
    assert row["amount_tax"] == Decimal("0.00")
    assert row["warehouse_id"] is None
    at = datetime(2026, 12, 1)
    data = arrow_batch(spec.name, [row], at, "test")
    landing = LocalLanding(tmp_path)
    path = landing.write(spec.name, "test", data)
    assert path == tmp_path / "odoo" / "sale_order" / "test.parquet"
    assert landing.write(spec.name, "test", data) == path
    assert pq.read_schema(path).equals(SCHEMAS[spec.name])
    assert pq.read_schema(path).field("write_date").type == pa.timestamp("us")
    assert pq.read_schema(path).field("amount_total").type == MONEY
    with pytest.raises(ValueError, match="already exists"):
        landing.write(spec.name, "test", arrow_batch(spec.name, [{**row, "id": 2}], at, "test"))
    assert pq.read_table(path).equals(data)
    with pytest.raises(ValueError, match="null fields.*id"):
        arrow_batch(spec.name, [{**row, "id": None}], at, "test")


def test_empty_parquet_and_volume_destination(tmp_path):
    from io import BytesIO
    from unittest.mock import Mock

    from databricks.sdk.errors import ResourceAlreadyExists

    landing = LocalLanding(tmp_path)
    path = landing.write_batches("sale_order", "empty", [])
    assert pq.read_table(path).num_rows == 0
    assert pq.read_schema(path).equals(SCHEMAS["sale_order"])
    workspace = Mock()
    volume = VolumeLanding(workspace, "workspace", "erp_analytics")
    remote = "/Volumes/workspace/erp_analytics_raw/landing/odoo/sale_order/empty.parquet"
    assert volume.upload(path) == remote
    workspace.files.create_directory.assert_called_with(remote.rsplit("/", 1)[0])
    workspace.files.upload_from.assert_called_with(remote, str(path), overwrite=False)
    workspace.files.upload_from.side_effect = ResourceAlreadyExists("exists")
    workspace.files.download.return_value.contents = BytesIO(path.read_bytes())
    assert volume.upload(path) == remote
    workspace.files.download.return_value.contents = BytesIO(b"unrelated")
    with pytest.raises(ValueError, match="different bytes"):
        volume.upload(path)


class ShortReads:
    """Download stream that returns at most a few bytes per read, like a chunked HTTP body."""

    def __init__(self, data: bytes, step: int = 7):
        self.data = data
        self.step = step
        self.position = 0

    def read(self, size: int = -1) -> bytes:
        size = self.step if size < 0 else min(size, self.step)
        chunk = self.data[self.position : self.position + size]
        self.position += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_existing_volume_file_comparison_tolerates_short_reads(tmp_path):
    from unittest.mock import Mock

    from databricks.sdk.errors import ResourceAlreadyExists

    at = datetime(2026, 11, 23, 13, 34, 54)
    spec = TABLES["sale_order"]
    path = LocalLanding(tmp_path).write(spec.name, "batch", arrow_batch(spec.name, [], at, "batch"))
    workspace = Mock()
    workspace.files.upload_from.side_effect = ResourceAlreadyExists("exists")
    volume = VolumeLanding(workspace, "workspace", "erp_analytics")
    content = path.read_bytes()
    workspace.files.download.return_value.contents = ShortReads(content)
    assert volume.upload(path).endswith("/sale_order/batch.parquet")
    changed = content[:-1] + bytes([content[-1] ^ 1])
    workspace.files.download.return_value.contents = ShortReads(changed)
    with pytest.raises(ValueError, match="different bytes"):
        volume.upload(path)
    workspace.files.download.return_value.contents = ShortReads(content + b"x")
    with pytest.raises(ValueError, match="different bytes"):
        volume.upload(path)
