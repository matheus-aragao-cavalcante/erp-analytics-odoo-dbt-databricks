# Odoo public demo smoke test

- Run date (UTC) 2026-12-08.
- Requested extraction protocol is JSON-2.
- Requested row cap per landed model is 50.
- Demo host is `demo1.odoo.com`.
- Odoo server version is `20.0+e`.

JSON-2 extraction completed.
Minted an ephemeral API key with a duration of 1 day.
Revoked the ephemeral API key.

Models attempted during field validation include `res.partner`, `sale.order`, `sale.order.line`, `purchase.order.line`, `stock.move`, `stock.location`, `stock.warehouse`.

| Landed table | Rows |
| --- | ---: |
| `res_partner` | 50 |
| `sale_order` | 50 |
| `sale_order_line` | 50 |
| `purchase_order_line` | 36 |
| `stock_move` | 50 |
