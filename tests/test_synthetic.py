from collections import Counter
from datetime import datetime

from ingestion.synthetic import Wholesale, batch_rows, generate


def test_default_scenario_has_plausible_finance_and_supply_patterns():
    company = Wholesale(42, 150)
    company.dimensions()
    for month in range(24):
        company.month(month)
    records = {
        name: [row for batch in company.batches for row in batch[name]]
        for name in company.batches[0]
    }
    assert len(records["res_partner"]) == 440
    assert len({row["vat"] for row in records["res_partner"]}) == 435
    assert len(records["product_category"]) == 12
    assert len({row["id"] for row in records["product_product"]}) == 300
    assert any(not row["active"] for row in records["product_product"])
    assert any(row["default_code"].endswith("  ") for row in records["product_product"])
    orders = records["sale_order"]
    months = Counter((row["date_order"].year, row["date_order"].month) for row in orders)
    assert len(months) == 24
    assert min(months) == (2024, 12)
    assert max(months) == (2026, 11)
    for year in (2025, 2026):
        assert months[year - 1, 12] > months[year, 1] > months[year, 2]
        assert months[year, 3] > months[year, 2]
    assert 0.02 < sum(row["state"] == "cancel" for row in orders) / len(orders) < 0.04
    assert {row["payment_state"] for row in records["account_move"]} >= {
        "not_paid",
        "partial",
        "paid",
    }
    assert {row["move_type"] for row in records["account_move"]} == {
        "out_invoice",
        "out_refund",
        "in_invoice",
    }
    totals = Counter()
    for line in records["account_move_line"]:
        totals[line["move_id"]] += line["price_total"]
    assert all(row["amount_total"] == totals[row["id"]] for row in records["account_move"])
    assert min(company.on_hand.values()) == 0
    assert any(move["origin"] == "Warehouse transfer" for move in records["stock_move"])

    first, second, third = {}, {}, {}
    batches = (first, second, third)
    for index, name, _, rows in batch_rows(company, records):
        batches[index][name] = {(row["id"], row["write_date"]) for row in rows}
    assert first["sale_order"] & second["sale_order"]
    assert third["product_product"] - second["product_product"]


def test_deterministic_three_batch_parquet_generation(tmp_path):
    import pyarrow.parquet as pq

    from ingestion.landing import LocalLanding
    from ingestion.schemas import SCHEMAS

    first = LocalLanding(tmp_path / "first")
    second = LocalLanding(tmp_path / "second")
    counts = generate(first, orders_per_month=4)
    assert counts == generate(second, orders_per_month=4)
    assert len(first.files()) == len(second.files()) == 30
    actual = Counter()
    extraction_dates = {
        "synthetic-001": datetime(2025, 8, 1),
        "synthetic-002": datetime(2026, 4, 1),
        "synthetic-003": datetime(2026, 12, 1),
    }
    for a, b in zip(first.files(), second.files(), strict=True):
        left, right = pq.read_table(a), pq.read_table(b)
        assert left.equals(right)
        name = a.parent.name
        actual[name] += left.num_rows
        assert left.schema.equals(SCHEMAS[name])
        assert all(value == a.stem for value in left["_batch_id"].to_pylist())
        assert all(
            extracted == extraction_dates[a.stem] and datetime(2024, 12, 1) <= written < extracted
            for written, extracted in zip(
                left["write_date"].to_pylist(), left["_extracted_at"].to_pylist(), strict=True
            )
        )
    assert actual == counts
