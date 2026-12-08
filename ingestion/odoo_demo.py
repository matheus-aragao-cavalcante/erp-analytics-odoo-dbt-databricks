"""Opt-in public Odoo demo smoke test with a one-day API key."""

import re
import xmlrpc.client as rpc
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .config import OdooSettings
from .odoo_client import USER_AGENT, OdooClient, OdooError, rpc_proxy

DEMO_URL = "https://demo.odoo.com/start"
KEY_DURATION_DAYS = 1
DEMO_TABLES = (
    "res_partner",
    "sale_order",
    "sale_order_line",
    "purchase_order_line",
    "stock_move",
)


class SmokeError(RuntimeError):
    """A smoke check failed after its outcome was recorded."""


def demo_info() -> dict:
    try:
        with rpc_proxy(DEMO_URL, 30) as starter:
            info = starter.start()
    except (OSError, rpc.Error) as exc:
        raise OdooError(f"Demo provisioning failed ({type(exc).__name__})") from None
    host = urlsplit(info["host"])
    if (
        host.scheme != "https"
        or not re.fullmatch(r"demo\d*\.odoo\.com", host.netloc)
        or host.path not in ("", "/")
        or host.query
        or host.fragment
    ):
        raise OdooError("Unexpected host from demo provisioning")
    return info


def _web(session, info, path, params):
    response = session.post(
        f"{info['host'].rstrip('/')}{path}",
        json={"jsonrpc": "2.0", "method": "call", "params": params},
        # Database selection via the web login payload allows Odoo to set a session cookie.
        headers={"User-Agent": USER_AGENT},
        timeout=30,
        allow_redirects=False,
    )
    if response.status_code != 200:
        raise OdooError(f"Demo web session: HTTP {response.status_code}", response.status_code)
    try:
        result = response.json()
    except ValueError:
        raise OdooError("Demo web session returned invalid JSON") from None
    if not isinstance(result, dict):
        raise OdooError("Demo web session returned an invalid JSON-RPC envelope")
    if "error" in result or "result" not in result:
        error = result.get("error")
        data = error.get("data") if isinstance(error, dict) else None
        name = data.get("name") if isinstance(data, dict) else None
        message = "Demo web session returned a JSON-RPC error"
        # Fault messages, arguments, and tracebacks can contain credentials.
        if isinstance(name, str) and re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", name):
            message = f"{message} ({name})"
        raise OdooError(message)
    return result["result"]


def _authenticate(session: requests.Session, info: dict) -> str | None:
    auth = _web(
        session,
        info,
        "/web/session/authenticate",
        {
            "db": info["database"],
            "login": info["user"],
            "password": info["password"],
        },
    )
    if not isinstance(auth, dict) or not auth.get("uid"):
        raise OdooError("Demo web authentication did not return a user")
    version = auth.get("server_version")
    if isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9.+~_-]+", version):
        return version
    return None


def mint_key(
    session: requests.Session,
    info: dict,
    *,
    on_authenticated: Callable[[str | None], None] | None = None,
) -> str:
    """Authenticate the web session and create a one-day API key."""
    version = _authenticate(session, info)
    if on_authenticated is not None:
        on_authenticated(version)

    def call(model, method, args, **kwargs):
        return _web(
            session,
            info,
            f"/web/dataset/call_kw/{model}/{method}",
            {
                "model": model,
                "method": method,
                "args": args,
                "kwargs": kwargs,
            },
        )

    wizard_model = "res.users.apikeys.description"
    wizard = call(
        wizard_model,
        "create",
        [{"name": "ERP analytics smoke test", "duration": str(KEY_DURATION_DAYS)}],
    )
    if isinstance(wizard, list):
        wizard = wizard[0]
    action = call(wizard_model, "make_key", [[wizard]])
    if action.get("res_model") == "res.users.identitycheck":
        action = call(
            "res.users.identitycheck",
            "run_check",
            [[action["res_id"]]],
            context={"password": info["password"]},
        )
    return action["context"]["default_key"]


def _safe_error(exc: Exception) -> str:
    # Other exceptions from HTTP libraries can include full URLs or request data.
    name = type(exc).__name__
    return f"{name}: {exc}" if isinstance(exc, OdooError) else name


def smoke_test(root: Path, limit: int, report: Path) -> tuple[str, dict[str, int]]:
    run_date = datetime.now(UTC).date()
    stage = "public demo provisioning"
    outcome = "Extraction did not complete."
    revocation = None
    revoked = False
    host = None
    server_version = None
    progress = None
    result = None
    client = None
    key = None

    def record_authentication(version: str | None) -> None:
        nonlocal server_version, stage
        server_version = version
        stage = "one-day API key creation"

    with requests.Session() as session:
        try:
            info = demo_info()
            host = urlsplit(info["host"]).hostname
            stage = "loading the Parquet extractor"
            from .extract import ExtractionProgress, extract
            from .landing import LocalLanding
            from .schemas import TABLES

            stage = "demo web authentication"
            key = mint_key(session, info, on_authenticated=record_authentication)
            stage = "JSON-2 client setup"
            client = OdooClient(
                OdooSettings(info["host"].rstrip("/"), info["database"], key),
                session,
            )
            progress = ExtractionProgress()
            result = extract(
                client,
                LocalLanding(root),
                None,
                version=20,
                tables=tuple(TABLES[name] for name in DEMO_TABLES),
                limit=limit,
                progress=progress,
            )
            outcome = "JSON-2 extraction completed."
        except Exception as exc:
            if progress is not None:
                stage = f"JSON-2 {progress.stage}"
            outcome = f"Failed during {stage} ({_safe_error(exc)})."
        finally:
            if key and client:
                try:
                    response = client.call_json2("res.users.apikeys", "revoke", {"key": key})
                    # Odoo returns null for methods with no return value.
                    if response is False:
                        raise OdooError("Revocation returned false")
                    revoked = True
                    revocation = "Revoked the ephemeral API key."
                except Exception as exc:
                    revocation = f"Failed during API key revocation ({_safe_error(exc)})."
            elif key:
                revocation = "Revocation could not be attempted."
            key_status = (
                f"Minted an ephemeral API key with a duration of {KEY_DURATION_DAYS} day."
                if key
                else "No API key was received."
            )
            report.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                "# Odoo public demo smoke test",
                "",
                f"- Run date (UTC) {run_date}.",
                "- Requested extraction protocol is JSON-2.",
                f"- Requested row cap per landed model is {limit}.",
            ]
            if host:
                lines.append(f"- Demo host is `{host}`.")
            if server_version:
                lines.append(f"- Odoo server version is `{server_version}`.")
            lines.extend(["", outcome, key_status])
            if revocation:
                lines.append(revocation)
            if progress and progress.models_attempted:
                models = ", ".join(f"`{model}`" for model in progress.models_attempted)
                lines.extend(["", f"Models attempted during field validation include {models}."])
            else:
                lines.extend(["", "No models reached field validation."])
            if progress and progress.landed_rows:
                lines.extend(["", "| Landed table | Rows |", "| --- | ---: |"])
                lines.extend(
                    f"| `{table}` | {count} |" for table, count in progress.landed_rows.items()
                )
            report.write_text("\n".join([*lines, ""]), encoding="utf-8")
    if result is None or not revoked:
        details = " ".join(filter(None, (outcome, key_status, revocation)))
        raise SmokeError(f"{details} See {report}")
    return result
