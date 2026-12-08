"""Canonical Arrow schemas and the Odoo 17–20 source-to-landing field maps."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import pyarrow as pa

from .values import money, timestamp, utc_naive

ID = pa.int64()
TEXT = pa.string()
BOOL = pa.bool_()
TIMESTAMP = pa.timestamp("us")
DATE = pa.date32()
MONEY = pa.decimal128(18, 2)
NUMBER = pa.float64()
INVOICE_TYPES = ["out_invoice", "out_refund", "in_invoice"]


@dataclass(frozen=True)
class Field:
    source: str
    type: pa.DataType
    target: str | None = None
    relation: bool = False
    required: bool = False

    @property
    def columns(self) -> tuple[pa.Field, ...]:
        name = self.target or self.source
        if self.relation:
            return (pa.field(f"{name}_id", ID), pa.field(f"{name}_name", TEXT))
        return (pa.field(name, self.type, nullable=not self.required),)

    @property
    def odoo_type(self) -> str | None:
        if self.relation:
            return "many2one"
        return {
            BOOL: "boolean",
            TIMESTAMP: "datetime",
            DATE: "date",
        }.get(self.type)

    def normalize(self, row: dict[str, Any]) -> dict[str, Any]:
        value = row[self.source]
        columns = self.columns
        if self.relation:
            if value is False or value is None:
                value = (None, None)
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise ValueError(f"{self.source} must be a many2one pair")
            # Odoo can return a related ID with a false display name.
            return {
                column.name: None if item is False else item
                for column, item in zip(columns, value, strict=True)
            }
        if value is False and self.type != BOOL:
            value = None
        if value is not None:
            if self.type == TIMESTAMP:
                value = timestamp(value)
            elif self.type == DATE:
                value = date.fromisoformat(value) if isinstance(value, str) else value
            elif self.type == MONEY:
                value = money(value)
        return {columns[0].name: value}


def many(source: str, target: str | None = None) -> Field:
    return Field(source, ID, target or source.removesuffix("_id"), relation=True)


@dataclass(frozen=True)
class Table:
    model: str
    fields: tuple[Field, ...]
    domain: tuple[tuple, ...] = ()
    extras: tuple[pa.Field, ...] = ()

    @property
    def name(self) -> str:
        return self.model.replace(".", "_")

    def source_fields(self, version: int) -> tuple[Field, ...]:
        overrides = FIELD_MAPS[version].get(self.model, {})
        mapped = (overrides.get(field.source, field) for field in self.fields)
        return tuple(field for field in mapped if field is not None)

    @property
    def schema(self) -> pa.Schema:
        return pa.schema(
            [
                *(column for field in self.fields for column in field.columns),
                *self.extras,
                pa.field("_extracted_at", TIMESTAMP, nullable=False),
                pa.field("_batch_id", TEXT, nullable=False),
            ]
        )

    def normalize(self, row: dict[str, Any], version: int) -> dict[str, Any]:
        normalized = {}
        for field in self.source_fields(version):
            normalized.update(field.normalize(row))
        if self.model == "product.product" and version == 17:
            normalized["is_storable"] = normalized["type"] == "product"
        if self.model == "purchase.order" and version < 19:
            normalized["locked"] = normalized["state"] == "done"
        return normalized


METADATA = (
    Field("id", ID, required=True),
    Field("create_date", TIMESTAMP),
    Field("write_date", TIMESTAMP, required=True),
)


def table(
    model: str, *fields: Field, domain: tuple[tuple, ...] = (), extras: tuple[pa.Field, ...] = ()
) -> Table:
    return Table(model, (*METADATA, *fields), domain, extras)


TABLES = {
    entry.name: entry
    for entry in (
        table(
            "res.partner",
            Field("name", TEXT),
            Field("ref", TEXT),
            Field("vat", TEXT),
            Field("city", TEXT),
            many("country_id"),
            many("state_id"),
            many("parent_id"),
            Field("is_company", BOOL),
            Field("active", BOOL),
            Field("customer_rank", ID),
            Field("supplier_rank", ID),
        ),
        table(
            "product.category", Field("name", TEXT), Field("complete_name", TEXT), many("parent_id")
        ),
        table(
            "product.product",
            Field("name", TEXT),
            Field("default_code", TEXT),
            many("product_tmpl_id"),
            many("categ_id"),
            many("uom_id"),
            Field("list_price", MONEY),
            Field("standard_price", MONEY),
            Field("type", TEXT),
            Field("is_storable", BOOL),
            Field("active", BOOL),
        ),
        table(
            "sale.order",
            Field("name", TEXT),
            many("partner_id"),
            many("warehouse_id"),
            many("currency_id"),
            Field("date_order", TIMESTAMP),
            Field("commitment_date", TIMESTAMP),
            Field("state", TEXT),
            Field("locked", BOOL),
            Field("invoice_status", TEXT),
            Field("amount_untaxed", MONEY),
            Field("amount_tax", MONEY),
            Field("amount_total", MONEY),
        ),
        table(
            "sale.order.line",
            many("order_id"),
            many("product_id"),
            many("product_uom_id", "uom"),
            Field("display_type", TEXT),
            Field("product_uom_qty", NUMBER),
            Field("qty_delivered", NUMBER),
            Field("qty_invoiced", NUMBER),
            Field("price_unit", MONEY),
            Field("discount", NUMBER),
            Field("price_subtotal", MONEY),
            Field("price_total", MONEY),
        ),
        table(
            "purchase.order",
            Field("name", TEXT),
            many("partner_id"),
            many("currency_id"),
            Field("date_order", TIMESTAMP),
            Field("date_approve", TIMESTAMP),
            Field("date_planned", TIMESTAMP),
            Field("state", TEXT),
            Field("locked", BOOL),
            Field("invoice_status", TEXT),
            Field("amount_untaxed", MONEY),
            Field("amount_tax", MONEY),
            Field("amount_total", MONEY),
        ),
        table(
            "purchase.order.line",
            many("order_id"),
            many("product_id"),
            many("uom_id"),
            Field("display_type", TEXT),
            Field("date_planned", TIMESTAMP),
            Field("product_qty", NUMBER),
            Field("qty_received", NUMBER),
            Field("qty_invoiced", NUMBER),
            Field("price_unit", MONEY),
            Field("discount", NUMBER),
            Field("price_subtotal", MONEY),
            Field("price_total", MONEY),
        ),
        table(
            "account.move",
            Field("name", TEXT),
            many("partner_id"),
            many("currency_id"),
            many("invoice_payment_term_id"),
            many("reversed_entry_id"),
            Field("move_type", TEXT),
            Field("state", TEXT),
            Field("payment_state", TEXT),
            Field("invoice_date", DATE),
            Field("invoice_date_due", DATE),
            Field("invoice_origin", TEXT),
            Field("amount_untaxed", MONEY),
            Field("amount_tax", MONEY),
            Field("amount_total", MONEY),
            Field("amount_residual", MONEY),
            domain=(("move_type", "in", INVOICE_TYPES),),
        ),
        table(
            "account.move.line",
            many("move_id"),
            many("product_id"),
            many("product_uom_id", "uom"),
            Field("name", TEXT),
            Field("display_type", TEXT),
            Field("parent_state", TEXT),
            Field("quantity", NUMBER),
            Field("price_unit", MONEY),
            Field("discount", NUMBER),
            Field("price_subtotal", MONEY),
            Field("price_total", MONEY),
            Field("balance", MONEY),
            domain=(("display_type", "=", "product"), ("move_id.move_type", "in", INVOICE_TYPES)),
        ),
        table(
            "stock.move",
            many("product_id"),
            many("uom_id"),
            many("location_id"),
            many("location_dest_id"),
            many("sale_line_id"),
            many("purchase_line_id"),
            Field("origin", TEXT),
            Field("state", TEXT),
            Field("date", TIMESTAMP),
            Field("date_deadline", TIMESTAMP),
            Field("quantity", NUMBER),
            Field("product_uom_qty", NUMBER),
            Field("product_qty", NUMBER),
            domain=(("state", "=", "done"),),
            extras=tuple(
                column
                for prefix in ("location", "location_dest")
                for column in (
                    pa.field(f"{prefix}_usage", TEXT),
                    pa.field(f"{prefix}_warehouse_id", ID),
                    pa.field(f"{prefix}_warehouse_name", TEXT),
                )
            ),
        ),
    )
}

# Keys are the default (20.0) source fields. None omits a version-specific field.
FIELD_MAPS = {
    17: {
        "product.product": {"is_storable": None},
        "purchase.order": {"locked": None},
        "sale.order.line": {"product_uom_id": many("product_uom", "uom")},
        "purchase.order.line": {"uom_id": many("product_uom", "uom")},
        "stock.move": {"uom_id": many("product_uom", "uom")},
    },
    18: {
        "purchase.order": {"locked": None},
        "sale.order.line": {"product_uom_id": many("product_uom", "uom")},
        "purchase.order.line": {"uom_id": many("product_uom", "uom")},
        "stock.move": {"uom_id": many("product_uom", "uom")},
    },
    19: {
        "purchase.order.line": {"uom_id": many("product_uom_id", "uom")},
        "stock.move": {"uom_id": many("product_uom", "uom")},
    },
    20: {},
}

SCHEMAS = {name: spec.schema for name, spec in TABLES.items()}


def arrow_batch(name: str, rows: list[dict], extracted_at: datetime, batch_id: str) -> pa.Table:
    schema = SCHEMAS[name]
    required = tuple(field.name for field in schema if not field.nullable)
    columns = frozenset(schema.names)
    augmented = []
    for row in rows:
        record = {**row, "_extracted_at": utc_naive(extracted_at), "_batch_id": batch_id}
        unexpected = record.keys() - columns
        missing = [key for key in required if record.get(key) is None]
        if unexpected or missing:
            raise ValueError(
                f"{name}: unexpected fields {sorted(unexpected)}, null fields {missing}"
            )
        augmented.append(record)
    return pa.Table.from_pylist(augmented, schema=schema)
