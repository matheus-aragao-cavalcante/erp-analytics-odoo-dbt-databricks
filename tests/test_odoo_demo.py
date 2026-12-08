from datetime import UTC, datetime
from unittest.mock import MagicMock, Mock

import pytest
import requests

from ingestion.odoo_client import OdooError
from ingestion.odoo_demo import SmokeError, mint_key, smoke_test

DEMO_INFO = {
    "host": "https://demo2.odoo.com",
    "database": "demo_200_test",
    "user": "demo-login",
    "password": "demo-password",
}


def response(payload, *, status=200):
    return Mock(status_code=status, json=Mock(return_value=payload))


def web_response(result):
    return response({"jsonrpc": "2.0", "id": None, "result": result})


def test_mint_key_uses_web_session_identity_check_and_one_day_duration():
    session = Mock(spec=requests.Session)
    replies = [
        {"uid": 2, "server_version": "20.0+e"},
        [7],
        {"res_model": "res.users.identitycheck", "res_id": 8},
        {"context": {"default_key": "fake-one-day-key"}},
    ]
    session.post.side_effect = [web_response(reply) for reply in replies]
    observe = Mock()
    assert mint_key(session, DEMO_INFO, on_authenticated=observe) == "fake-one-day-key"
    observe.assert_called_once_with("20.0+e")
    calls = session.post.call_args_list
    assert calls[0].args[0] == "https://demo2.odoo.com/web/session/authenticate"
    assert calls[0].kwargs["json"]["params"] == {
        "db": "demo_200_test",
        "login": "demo-login",
        "password": "demo-password",
    }
    assert calls[1].kwargs["json"]["params"]["args"][0]["duration"] == "1"
    assert calls[2].kwargs["json"]["params"]["args"] == [[7]]
    assert calls[3].kwargs["json"]["params"] == {
        "model": "res.users.identitycheck",
        "method": "run_check",
        "args": [[8]],
        "kwargs": {"context": {"password": "demo-password"}},
    }
    assert all("X-Odoo-Database" not in call.kwargs["headers"] for call in calls)


def test_web_rpc_error_includes_only_the_exception_class():
    session = Mock(spec=requests.Session)
    fault = response(
        {
            "jsonrpc": "2.0",
            "id": None,
            "error": {
                "code": 100,
                "message": "private message",
                "data": {
                    "name": "odoo.http.session.SessionExpiredException",
                    "message": "private detail",
                    "arguments": ["demo-password"],
                    "debug": "private traceback",
                    "context": {"key": "private token"},
                },
            },
        }
    )
    session.post.side_effect = [web_response({"uid": 2}), fault]
    with pytest.raises(OdooError) as error:
        mint_key(session, DEMO_INFO)
    assert str(error.value) == (
        "Demo web session returned a JSON-RPC error (odoo.http.session.SessionExpiredException)"
    )


@pytest.mark.parametrize("failure", [None, "extraction", "revocation"])
def test_smoke_reports_observations_and_uses_route_specific_headers(tmp_path, monkeypatch, failure):
    from ingestion.schemas import TABLES

    session = MagicMock(spec=requests.Session)
    session.__enter__.return_value = session
    key = "fake-one-day-key"
    partner = dict.fromkeys(
        (field.source for field in TABLES["res_partner"].source_fields(20)), False
    )
    partner.update(id=233, name="Deco Addict", write_date="2026-11-23 13:34:54", active=True)
    field_replies = [
        response(
            {field.source: {"type": field.odoo_type or "char"} for field in spec.source_fields(20)}
        )
        for spec in (TABLES["res_partner"], TABLES["sale_order"])
    ]
    auth = web_response({"uid": 2, "server_version": "20.0+e", "session_id": "fake-session"})
    session.post.side_effect = [
        auth,
        web_response([7]),
        web_response({"context": {"default_key": key}}),
        *field_replies,
        response([partner]),
        response({}, status=500) if failure == "extraction" else response([]),
        response(False if failure == "revocation" else None),
    ]
    monkeypatch.setattr("ingestion.odoo_demo.demo_info", lambda: DEMO_INFO)
    monkeypatch.setattr("ingestion.odoo_demo.requests.Session", lambda: session)
    monkeypatch.setattr("ingestion.odoo_demo.DEMO_TABLES", ("res_partner", "sale_order"))
    report = tmp_path / "report.md"
    before = datetime.now(UTC).date()
    if failure:
        with pytest.raises(SmokeError, match="Failed during"):
            smoke_test(tmp_path / "landing", 50, report)
    else:
        _, counts = smoke_test(tmp_path / "landing", 50, report)
        assert counts == {"res_partner": 1, "sale_order": 0}

    calls = session.post.call_args_list
    assert all("/web/" in call.args[0] for call in calls[:3])
    assert all("X-Odoo-Database" not in call.kwargs["headers"] for call in calls[:3])
    for call in calls[3:]:
        assert "/json/2/" in call.args[0]
        assert call.kwargs["headers"]["X-Odoo-Database"] == DEMO_INFO["database"]
    assert calls[-2].kwargs["json"]["limit"] == 50
    assert calls[-1].args[0].endswith("/json/2/res.users.apikeys/revoke")
    assert calls[-1].kwargs["json"] == {"key": key}

    recorded = report.read_text(encoding="utf-8")
    assert any(f"Run date (UTC) {day}." in recorded for day in (before, datetime.now(UTC).date()))
    assert "Demo host is `demo2.odoo.com`" in recorded
    assert "Odoo server version is `20.0+e`" in recorded
    assert "Requested extraction protocol is JSON-2" in recorded
    assert "Requested row cap per landed model is 50" in recorded
    assert "`res.partner`, `sale.order`" in recorded
    assert "| `res_partner` | 1 |" in recorded
    assert "duration of 1 day" in recorded
    assert all(secret not in recorded for secret in (DEMO_INFO["password"], key, "fake-session"))
    if failure == "extraction":
        assert "Failed during JSON-2 extraction for sale.order (OdooError:" in recorded
        assert "| `sale_order` |" not in recorded
    else:
        assert "| `sale_order` | 0 |" in recorded
    if failure == "revocation":
        assert "Failed during API key revocation (OdooError: Revocation returned false)" in recorded
    else:
        assert "Revoked the ephemeral API key" in recorded


def test_provisioning_failure_persists_an_observed_outcome(tmp_path, monkeypatch):
    provision = Mock(side_effect=OdooError("Demo provisioning failed (PermissionError)"))
    mint = Mock()
    monkeypatch.setattr("ingestion.odoo_demo.demo_info", provision)
    monkeypatch.setattr("ingestion.odoo_demo.mint_key", mint)
    report = tmp_path / "report.md"
    with pytest.raises(SmokeError, match="provisioning"):
        smoke_test(tmp_path / "landing", 50, report)
    assert "PermissionError" in report.read_text(encoding="utf-8")
    assert "No API key was received" in report.read_text(encoding="utf-8")
    mint.assert_not_called()
