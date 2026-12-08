"""Deterministic order-to-cash and stock history for Cobaltine Wholesale."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from random import Random
from typing import TYPE_CHECKING

from .values import money

if TYPE_CHECKING:
    from .landing import LocalLanding

START = datetime(2024, 12, 1)
END = datetime(2026, 12, 1)
CATEGORIES = (
    "Rice and grains",
    "Pasta",
    "Canned food",
    "Cooking oil",
    "Beverages",
    "Snacks",
    "Condiments",
    "Baking supplies",
    "Paper goods",
    "Laundry",
    "Surface care",
    "Dish care",
)
SEGMENTS = ("supermarket", "convenience", "restaurant", "institutional")
WAREHOUSES = ((1, "Fortaleza DC"), (2, "Recife DC"))
INTERNAL = {1: (101, "Fortaleza / Stock"), 2: (102, "Recife / Stock")}
WAREHOUSE_BY_LOCATION = {INTERNAL[key][0]: (key, name) for key, name in WAREHOUSES}
VENDOR_LOCATION = (201, "Vendors")
CUSTOMER_LOCATION = (202, "Customers")
ADJUSTMENT = (203, "Inventory adjustment")
EXTERNAL_USAGE = {201: "supplier", 202: "customer", 203: "inventory"}
INVOICE_PREFIX = {"in_invoice": "BILL", "out_refund": "RFD", "out_invoice": "INV"}
UOM = (1, "Units")
CURRENCY = (1, "BRL")
ZERO = Decimal("0.00")


def _month(index: int) -> datetime:
    years, month = divmod(START.month - 1 + index, 12)
    return datetime(START.year + years, month + 1, 1)


def _batch_index(when: datetime) -> int:
    months = (when.year - START.year) * 12 + when.month - START.month
    return max(0, min(2, months // 8))


def _relation(field: str, value: tuple[int, str]) -> dict:
    return {f"{field}_id": value[0], f"{field}_name": value[1]}


def _amounts(subtotal: Decimal) -> dict:
    return {"amount_untaxed": subtotal, "amount_tax": ZERO, "amount_total": subtotal}


class Wholesale:
    def __init__(self, seed: int, orders_per_month: int):
        self.rng = Random(seed)
        self.orders_per_month = orders_per_month
        self.batches = [defaultdict(list) for _ in range(3)]
        self.ids = Counter()
        self.on_hand = Counter()
        self.customers = []
        self.vendors = []
        self.products = {}
        self.starting_costs = {}
        self.prices = {}
        self.costs = {}
        self.demand_weights = {}

    def new(self, table: str, when: datetime, **values) -> dict:
        self.ids[table] += 1
        return self.version(table, {"id": self.ids[table], "create_date": when, **values}, when)

    def version(self, table: str, row: dict, when: datetime, **values) -> dict:
        result = {**row, **values, "write_date": when}
        self.batches[_batch_index(when)][table].append(result)
        return result

    def dimensions(self) -> None:
        opened = START
        for index in range(1, 441):
            customer = index <= 400
            segment = SEGMENTS[(index - 1) % len(SEGMENTS)]
            role = "Buyer" if customer else "Supplier"
            name = f"{role} {index:04d} Comércio Fictício"
            # The VAT strings are deliberate fictional identifiers. The first five
            # duplicates represent separate ERP records for the same legal entity.
            vat_index = index - 5 if 6 <= index <= 10 else index
            self.new(
                "res_partner",
                opened,
                name=name,
                vat=f"BR-FICTIONAL-{vat_index:06d}",
                ref=f"{segment}:{index:04d}" if customer else f"vendor:{index:04d}",
                city=("Fortaleza" if index % 2 else "Recife") if index % 29 else None,
                is_company=True,
                active=True,
                customer_rank=int(customer),
                supplier_rank=int(not customer),
                **_relation("country", (31, "Brazil")),
            )
            (self.customers if customer else self.vendors).append((index, name))
        for category in CATEGORIES:
            self.new("product_category", opened, name=category, complete_name=category)
        for index in range(1, 301):
            name = f"{CATEGORIES[(index - 1) % 12]} Item {index:03d}"
            category_id = (index - 1) % 12 + 1
            cost = money(self.rng.uniform(4, 65))
            price = money(cost * Decimal("1.33"))
            code = f"SKU-{index:04d}"
            if index % 13 == 0:
                code = f"sKu-{index:04d}  "
            self.products[index] = self.new(
                "product_product",
                opened,
                name=name,
                default_code=code,
                type="consu",
                is_storable=True,
                active=True,
                standard_price=cost,
                list_price=price,
                **_relation("product_tmpl", (index, name)),
                **_relation("categ", (category_id, CATEGORIES[category_id - 1])),
                **_relation("uom", UOM),
            )
            self.starting_costs[index] = self.costs[index] = cost
            self.prices[index] = price
            self.demand_weights[index] = 5 if index <= 40 else 2 if index <= 120 else 1
            for warehouse, _ in WAREHOUSES:
                qty = self.rng.randint(2, 8) if index <= 5 else self.rng.randint(45, 95)
                self.stock(index, opened, qty, ADJUSTMENT, INTERNAL[warehouse], "Opening stock")

    def update_products(self, index: int, when: datetime) -> None:
        if not index:
            return
        for product_id, row in self.products.items():
            if not row["active"]:
                continue
            shock = Decimal("1")
            if product_id <= 24 and index >= 10:
                shock = Decimal("1.16")
            if 80 <= product_id <= 99 and index >= 16:
                shock = Decimal("1.12")
            cost = money(self.starting_costs[product_id] * Decimal("1.005") ** index * shock)
            price = self.prices[product_id]
            if index % 6 == 0 and product_id % 4 != 0:
                price = money(cost * Decimal("1.33"))
            active = not (index == 21 and product_id % 27 == 0)
            new_values = {"standard_price": cost, "list_price": price, "active": active}
            if any(row[key] != value for key, value in new_values.items()):
                self.products[product_id] = self.version("product_product", row, when, **new_values)
            self.costs[product_id], self.prices[product_id] = cost, price

    def product(self, product_id: int) -> tuple[int, str]:
        return product_id, self.products[product_id]["name"]

    def stock(
        self,
        product_id,
        when,
        qty,
        source,
        destination,
        origin,
        *,
        sale_line=None,
        purchase_line=None,
        deadline=None,
        demand=None,
    ) -> None:
        fields = {}
        for key, location, sign in (("location", source, -1), ("location_dest", destination, 1)):
            fields.update(_relation(key, location))
            warehouse = WAREHOUSE_BY_LOCATION.get(location[0])
            fields[f"{key}_usage"] = "internal" if warehouse else EXTERNAL_USAGE[location[0]]
            if warehouse:
                fields.update(_relation(f"{key}_warehouse", warehouse))
                self.on_hand[warehouse[0], product_id] += sign * qty
        if sale_line:
            fields.update(_relation("sale_line", sale_line))
        if purchase_line:
            fields.update(_relation("purchase_line", purchase_line))
        demand = qty if demand is None else demand
        self.new(
            "stock_move",
            when,
            **fields,
            date=when,
            date_deadline=deadline,
            origin=origin,
            state="done",
            quantity=qty,
            product_uom_qty=demand,
            product_qty=demand,
            **_relation("product", self.product(product_id)),
            **_relation("uom", UOM),
        )

    def invoice(self, partner, when, kind, lines, origin, *, reverse=None) -> dict:
        amount = sum((line[3] for line in lines), ZERO)
        term = (28, 42, 56)[partner[0] % 3] if kind != "in_invoice" else (28, 42)[partner[0] % 2]
        due = when + timedelta(days=term)
        immediate = kind == "out_refund"
        name = f"{INVOICE_PREFIX[kind]}/{self.ids['account_move'] + 1:06d}"
        reference = _relation("reversed_entry", (reverse["id"], reverse["name"])) if reverse else {}
        invoice = self.new(
            "account_move",
            when,
            name=name,
            move_type=kind,
            state="posted",
            payment_state="paid" if immediate else "not_paid",
            invoice_date=when.date(),
            invoice_date_due=due.date(),
            invoice_origin=origin,
            amount_residual=ZERO if immediate else amount,
            **reference,
            **_amounts(amount),
            **_relation("partner", partner),
            **_relation("currency", CURRENCY),
            **_relation("invoice_payment_term", (term, f"{term} Days")),
        )
        for product_id, qty, price, subtotal, discount in lines:
            self.new(
                "account_move_line",
                when,
                name=self.product(product_id)[1],
                display_type="product",
                parent_state="posted",
                quantity=qty,
                price_unit=price,
                discount=discount,
                price_subtotal=subtotal,
                price_total=subtotal,
                balance=-subtotal if kind == "out_invoice" else subtotal,
                **_relation("move", (invoice["id"], name)),
                **_relation("product", self.product(product_id)),
                **_relation("uom", UOM),
            )
        if immediate or (kind == "out_invoice" and partner[0] % 29 == 0):
            return invoice
        late = kind == "out_invoice" and partner[0] % 9 == 0
        delay = self.rng.randint(23, 76) if late else self.rng.randint(-7, 14)
        settled = due + timedelta(days=delay)
        if late and due < END:
            self.version(
                "account_move",
                invoice,
                due,
                payment_state="partial",
                amount_residual=money(amount * Decimal("0.60")),
            )
        if settled < END:
            self.version(
                "account_move", invoice, settled, payment_state="paid", amount_residual=ZERO
            )
        return invoice

    def sale(self, when: datetime, warehouse: tuple[int, str], active_ids: list[int]) -> None:
        partner = self.rng.choice(self.customers)
        cancelled = self.rng.random() < 0.03
        items = self.rng.choices(
            active_ids, [self.demand_weights[p] for p in active_ids], k=self.rng.randint(1, 5)
        )
        plan = []
        total = ZERO
        for product_id, repeats in Counter(items).items():
            qty = self.rng.randint(3, 18) * repeats
            available = self.on_hand[warehouse[0], product_id]
            delivered = min(qty, available) if not cancelled else 0
            if delivered > 2 and self.rng.random() < 0.08:
                delivered -= self.rng.randint(1, delivered // 2)
            discount = self.rng.choice((0, 0, 0, 3, 5, 8, 12))
            price = self.prices[product_id]
            prorated = price * Decimal(100 - discount) / 100
            subtotal = money(prorated * qty)
            plan.append(
                (product_id, qty, delivered, price, subtotal, money(prorated * delivered), discount)
            )
            total += subtotal
        name = f"SO{self.ids['sale_order'] + 1:06d}"
        invoice_lines = []
        deadline = when + timedelta(days=2)
        fulfilled = any(line[2] for line in plan)
        status = "invoiced" if fulfilled else "no"
        order = self.new(
            "sale_order",
            when,
            name=name,
            state="cancel" if cancelled else "sale",
            locked=False,
            invoice_status=status,
            date_order=when,
            commitment_date=deadline,
            **_relation("partner", partner),
            **_relation("warehouse", warehouse),
            **_relation("currency", CURRENCY),
            **_amounts(total),
        )
        for product_id, qty, delivered, price, subtotal, billed, discount in plan:
            product = self.product(product_id)
            line = self.new(
                "sale_order_line",
                when,
                product_uom_qty=qty,
                qty_delivered=0,
                qty_invoiced=0,
                price_unit=price,
                discount=discount,
                price_subtotal=subtotal,
                price_total=subtotal,
                **_relation("order", (order["id"], name)),
                **_relation("product", product),
                **_relation("uom", UOM),
            )
            if delivered:
                shipped = when + timedelta(hours=2)
                self.stock(
                    product_id,
                    shipped,
                    delivered,
                    INTERNAL[warehouse[0]],
                    CUSTOMER_LOCATION,
                    name,
                    sale_line=(line["id"], name),
                    deadline=deadline,
                    demand=qty,
                )
                self.version(
                    "sale_order_line",
                    line,
                    shipped,
                    qty_delivered=delivered,
                    qty_invoiced=delivered,
                )
                invoice_lines.append((product_id, delivered, price, billed, discount))
        if not invoice_lines:
            return
        invoiced_at = when + timedelta(hours=3)
        invoice = self.invoice(partner, invoiced_at, "out_invoice", invoice_lines, name)
        if self.rng.random() < 0.015:
            credit_at = invoiced_at + timedelta(days=4)
            if credit_at < END:
                self.invoice(
                    partner, credit_at, "out_refund", invoice_lines[:1], name, reverse=invoice
                )

    def purchase(self, approved, planned, received, warehouse, partner, product_ids) -> None:
        name = f"PO{self.ids['purchase_order'] + 1:06d}"
        lines = []
        for product_id in product_ids:
            if product_id <= 5:
                qty = self.rng.randint(3, 11)
            else:
                projected = 105 if product_id <= 40 else 60
                qty = max(12, projected - self.on_hand[warehouse[0], product_id])
            fulfilled = qty - qty // 4 if self.rng.random() < 0.12 else qty
            cost = self.costs[product_id]
            lines.append((product_id, qty, fulfilled, cost))
        value = sum((qty * cost for _, qty, _, cost in lines), ZERO)
        order = self.new(
            "purchase_order",
            approved,
            name=name,
            date_order=approved,
            date_approve=approved,
            date_planned=planned,
            state="purchase",
            locked=False,
            invoice_status="to invoice",
            **_relation("partner", partner),
            **_relation("currency", CURRENCY),
            **_amounts(value),
        )
        self.version("purchase_order", order, received, locked=True, invoice_status="invoiced")
        billed = []
        for product_id, qty, fulfilled, cost in lines:
            line = self.new(
                "purchase_order_line",
                approved,
                date_planned=planned,
                product_qty=qty,
                qty_received=0,
                qty_invoiced=0,
                price_unit=cost,
                discount=0,
                price_subtotal=qty * cost,
                price_total=qty * cost,
                **_relation("order", (order["id"], name)),
                **_relation("product", self.product(product_id)),
                **_relation("uom", UOM),
            )
            self.version(
                "purchase_order_line",
                line,
                received,
                qty_received=fulfilled,
                qty_invoiced=fulfilled,
            )
            self.stock(
                product_id,
                received,
                fulfilled,
                VENDOR_LOCATION,
                INTERNAL[warehouse[0]],
                name,
                purchase_line=(line["id"], name),
                deadline=planned,
                demand=qty,
            )
            billed.append((product_id, fulfilled, cost, fulfilled * cost, 0))
        self.invoice(partner, received, "in_invoice", billed, name)

    def month(self, index: int) -> None:
        start = _month(index)
        self.update_products(index, start)
        active = [key for key, product in self.products.items() if product["active"]]
        demand = self.orders_per_month * (1 + index * 0.016)
        season = {2: 0.76, 3: 0.96, 11: 1.13, 12: 1.52}.get(start.month, 1)
        volume = round(demand * season * self.rng.uniform(0.9, 1.1))
        days = (_month(index + 1) - start).days
        events = []
        for _ in range(volume):
            when = start + timedelta(
                days=self.rng.randint(1, days - 2), hours=9, minutes=self.rng.randrange(360)
            )
            events.append((when, "sale", self.rng.choice(WAREHOUSES)))
        for warehouse in WAREHOUSES:
            candidates = sorted(
                active,
                key=lambda key: (
                    self.on_hand[warehouse[0], key] / self.demand_weights[key],
                    self.rng.random(),
                ),
            )
            for offset in range(0, 144, 12):
                vendor = self.rng.choice(self.vendors)
                planned = start + timedelta(days=self.rng.randint(5, 16), hours=7)
                delay = self.rng.randint(4, 10) if vendor[0] % 6 == 0 else self.rng.randint(-2, 3)
                received = planned + timedelta(days=delay)
                events.append(
                    (
                        received,
                        "purchase",
                        (
                            start,
                            planned,
                            warehouse,
                            vendor,
                            candidates[offset : offset + 12],
                        ),
                    )
                )
        for when, event, values in sorted(events, key=lambda item: item[0]):
            if event == "sale":
                self.sale(when, values, active)
            else:
                approved, planned, warehouse, partner, items = values
                self.purchase(approved, planned, when, warehouse, partner, items)
        when = _month(index + 1) - timedelta(hours=1)
        for product_id in self.rng.sample(active, 10):
            if self.on_hand[1, product_id] > 12:
                self.stock(product_id, when, 8, INTERNAL[1], INTERNAL[2], "Warehouse transfer")
            if self.on_hand[2, product_id] > 3:
                self.stock(product_id, when, 2, INTERNAL[2], ADJUSTMENT, "Cycle count adjustment")


def batch_rows(company: Wholesale, tables):
    lookback = {table: [] for table in tables}
    for index, batch in enumerate(company.batches):
        extracted_at = _month((index + 1) * 8)
        for table in tables:
            rows = sorted(
                [*lookback[table], *batch[table]], key=lambda row: (row["write_date"], row["id"])
            )
            if rows:
                floor = rows[-1]["write_date"] - timedelta(minutes=10)
                lookback[table] = [row for row in rows if row["write_date"] >= floor]
            yield index, table, extracted_at, rows


def generate(
    landing: "LocalLanding",
    *,
    seed: int = 42,
    orders_per_month: int = 150,
) -> dict[str, int]:
    from .schemas import SCHEMAS, arrow_batch

    if orders_per_month < 1:
        raise ValueError("Synthetic orders per month must be positive")
    batch_ids = ("synthetic-001", "synthetic-002", "synthetic-003")
    if any(path.stem not in batch_ids for path in landing.files()):
        raise ValueError("Use a separate landing directory for synthetic and live Odoo data")
    company = Wholesale(seed, orders_per_month)
    company.dimensions()
    for month in range(24):
        company.month(month)
    totals = dict.fromkeys(SCHEMAS, 0)
    for index, table, extracted_at, rows in batch_rows(company, SCHEMAS):
        batch_id = batch_ids[index]
        landing.write(table, batch_id, arrow_batch(table, rows, extracted_at, batch_id))
        totals[table] += len(rows)
    return totals
