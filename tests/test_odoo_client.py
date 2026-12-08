from unittest.mock import MagicMock, Mock

import pytest
import requests

from ingestion.config import OdooSettings
from ingestion.odoo_client import OdooClient, OdooError, with_retry


def response(status, payload):
    result = requests.Response()
    result.status_code = status
    result.json = Mock(return_value=payload)
    return result


def test_json2_sends_named_parameters_and_returns_raw_odoo_records():
    session = Mock(spec=requests.Session)
    rows = [
        {
            "id": 7,
            "partner_id": [233, "Deco Addict"],
            "state": "sale",
            "write_date": "2026-11-23 13:34:54",
            "commitment_date": False,
        }
    ]
    session.post.return_value = response(200, rows)
    settings = OdooSettings("https://erp.example.com", "db", "fake-key")
    client = OdooClient(settings, session)
    fields = list(rows[0])
    assert client.search_read("sale.order", [], fields, "id asc", 500, 0) == rows
    session.post.assert_called_once_with(
        "https://erp.example.com/json/2/sale.order/search_read",
        json={
            "context": {"lang": "en_US", "active_test": False},
            "domain": [],
            "fields": fields,
            "order": "id asc",
            "limit": 500,
            "offset": 0,
        },
        headers={
            "Authorization": "bearer fake-key",
            "X-Odoo-Database": "db",
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "erp-analytics-extractor",
        },
        timeout=30,
        allow_redirects=False,
    )


@pytest.mark.parametrize("status", [401, 403, 404, 422, 500])
def test_json2_fails_fast_on_permanent_odoo_errors(status):
    session = Mock(spec=requests.Session)
    session.post.return_value = response(
        status,
        {
            "name": "builtins.ValueError",
            "message": "Invalid field",
            "arguments": ["Invalid field"],
            "context": {},
            "debug": "private traceback",
        },
    )
    client = OdooClient(OdooSettings("https://erp.example.com", "db", "fake-key"), session)
    match = "rotate the key" if status == 401 else f"HTTP {status}"
    with pytest.raises(OdooError, match=match) as error:
        client.fields_get("sale.order", ["id"])
    assert error.value.status == status
    assert session.post.call_count == 1
    assert "private traceback" not in str(error.value)


def test_json2_retries_throttle_conflict_gateway_and_reconnect(monkeypatch):
    operation = Mock(
        side_effect=[
            OdooError("throttled", 429),
            OdooError("unavailable", 503),
            requests.ConnectionError(),
            OdooError("locked", 409),
            {"ok": True},
        ]
    )
    delays = []
    assert with_retry(operation, sleep=delays.append, jitter=lambda low, high: high) == {"ok": True}
    assert delays == [0.75, 1.5, 3.0, 6.0]

    session = Mock(spec=requests.Session)
    session.post.side_effect = [response(502, {}), response(504, {}), response(200, [])]
    monkeypatch.setattr(
        "ingestion.odoo_client.with_retry",
        lambda operation: with_retry(
            operation,
            sleep=delays.append,
            jitter=lambda low, high: low,
        ),
    )
    client = OdooClient(OdooSettings("https://erp.example.com", "db", "fake-key"), session)
    assert client.search_read("res.partner", [], ["id"], "id asc", 500, 0) == []
    assert delays[-2:] == [0.5, 1.0]


def test_retries_are_bounded():
    operation = Mock(side_effect=OdooError("HTTP 429", 429))
    delays = []
    with pytest.raises(OdooError, match="429"):
        with_retry(operation, sleep=delays.append, jitter=lambda low, high: low)
    assert operation.call_count == 5
    assert delays == [0.5, 1, 2, 4]


def test_xmlrpc_authenticates_once_and_uses_the_same_search_read_interface(monkeypatch):
    proxy = Mock()
    common = Mock()
    common.authenticate.return_value = 7
    target = Mock()
    target.execute_kw.side_effect = [
        {"id": {"type": "integer"}},
        [{"id": 4, "partner_id": [17, "A customer"], "commitment_date": False}],
    ]
    contexts = []
    for service in (common, target, target):
        manager = MagicMock()
        manager.__enter__.return_value = service
        contexts.append(manager)
    proxy.side_effect = contexts
    monkeypatch.setattr("ingestion.odoo_client.rpc_proxy", proxy)
    settings = OdooSettings(
        "https://erp.example.com",
        "db",
        "fake-key",
        17,
        "xmlrpc",
        login="bot@example.com",
    )
    client = OdooClient(settings, Mock(spec=requests.Session))
    assert client.fields_get("sale.order", ["id"]) == {"id": {"type": "integer"}}
    domain = [["id", ">", 1]]
    fields = ["id", "partner_id", "commitment_date"]
    assert client.search_read("sale.order", domain, fields, "id asc", 500, 0)[0]["id"] == 4
    common.authenticate.assert_called_once_with("db", "bot@example.com", "fake-key", {})
    target.execute_kw.assert_called_with(
        "db",
        7,
        "fake-key",
        "sale.order",
        "search_read",
        [domain],
        {
            "context": {"lang": "en_US", "active_test": False},
            "fields": fields,
            "order": "id asc",
            "limit": 500,
            "offset": 0,
        },
    )
    assert [call.args[0] for call in proxy.call_args_list] == [
        "https://erp.example.com/xmlrpc/2/common",
        "https://erp.example.com/xmlrpc/2/object",
        "https://erp.example.com/xmlrpc/2/object",
    ]
    assert all(call.args[2]["X-Odoo-Database"] == "db" for call in proxy.call_args_list)
