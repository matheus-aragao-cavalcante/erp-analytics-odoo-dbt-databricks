"""Odoo JSON-2 and deprecated XML-RPC transports with shared retry rules."""

import random
import time
import xmlrpc.client as rpc
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import requests

from .config import OdooSettings

RETRY_STATUSES = {409, 429, 502, 503, 504}
CONTEXT = {"lang": "en_US", "active_test": False}
USER_AGENT = "erp-analytics-extractor"


class OdooError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _http_error(operation: str, status: int) -> OdooError:
    hint = "; rotate the key and update ODOO_API_KEY" if status == 401 else ""
    return OdooError(f"{operation}: HTTP {status}{hint}", status)


def with_retry(
    operation: Callable[[], Any],
    *,
    sleep: Callable[[float], None] = time.sleep,
    jitter: Callable[[float, float], float] = random.uniform,
) -> Any:
    for attempt in range(5):
        try:
            return operation()
        except OdooError as exc:
            if exc.status not in RETRY_STATUSES or attempt == 4:
                raise
        except requests.exceptions.SSLError:
            raise OdooError("Odoo TLS verification failed") from None
        except (requests.ConnectionError, requests.Timeout, OSError) as exc:
            if attempt == 4:
                raise OdooError(f"Odoo connection failed ({type(exc).__name__})") from None
        delay = 0.5 * 2**attempt
        sleep(delay + jitter(0, delay / 2))


class _TimedTransportMixin:
    def __init__(self, *, timeout: int, **kwargs):
        super().__init__(**kwargs)
        self.timeout = timeout

    def make_connection(self, host):
        connection = super().make_connection(host)
        connection.timeout = self.timeout
        return connection

    def request(self, host, handler, request_body, verbose=False):
        # Backoff is shared with JSON-2, including reconnects.
        return self.single_request(host, handler, request_body, verbose)


class _TimedHTTP(_TimedTransportMixin, rpc.Transport):
    pass


class _TimedHTTPS(_TimedTransportMixin, rpc.SafeTransport):
    pass


def rpc_proxy(url: str, timeout: int, headers: dict[str, str] | None = None):
    transport_class = _TimedHTTPS if url.startswith("https://") else _TimedHTTP
    transport = transport_class(timeout=timeout, headers=list((headers or {}).items()))
    return rpc.ServerProxy(url, transport=transport, allow_none=True)


class OdooClient:
    def __init__(self, settings: OdooSettings, session: requests.Session):
        self.settings = settings
        self.session = session
        self._uid: int | None = None

    @property
    def database_headers(self) -> dict[str, str]:
        return {"X-Odoo-Database": self.settings.database, "User-Agent": USER_AGENT}

    def search_read(self, model, domain, fields, order, limit, offset) -> list[dict]:
        result = self._call(
            model,
            "search_read",
            {
                "domain": domain,
                "fields": fields,
                "order": order,
                "limit": limit,
                "offset": offset,
            },
        )
        if not isinstance(result, list) or any(not isinstance(row, dict) for row in result):
            raise OdooError(f"{model}.search_read: expected a list of Odoo records")
        return result

    def fields_get(self, model: str, fields: list[str]) -> dict:
        result = self._call(model, "fields_get", {"allfields": fields, "attributes": ["type"]})
        if not isinstance(result, dict):
            raise OdooError(f"{model}.fields_get: expected an Odoo field dictionary")
        return result

    def _call(self, model: str, method: str, params: dict) -> Any:
        if self.settings.protocol == "json2":
            return self.call_json2(model, method, {"context": CONTEXT, **params})
        return with_retry(lambda: self._xml_call(model, method, params))

    def call_json2(self, model: str, method: str, payload: dict, *, retry: bool = True) -> Any:
        operation = f"{model}.{method}"
        url = f"{self.settings.url}/json/2/{quote(model, safe='.')}/{quote(method, safe='_')}"

        def request():
            response = self.session.post(
                url,
                json=payload,
                headers={
                    **self.database_headers,
                    "Authorization": f"bearer {self.settings.api_key}",
                    "Content-Type": "application/json; charset=utf-8",
                },
                timeout=self.settings.timeout,
                allow_redirects=False,
            )
            if response.status_code != 200:
                raise _http_error(operation, response.status_code)
            try:
                return response.json()
            except ValueError:
                raise OdooError(f"{operation}: expected a JSON-2 response") from None

        return with_retry(request) if retry else request()

    def _xml_call(self, model: str, method: str, params: dict) -> Any:
        settings = self.settings
        try:
            if self._uid is None:
                with rpc_proxy(
                    f"{settings.url}/xmlrpc/2/common", settings.timeout, self.database_headers
                ) as common:
                    uid = common.authenticate(
                        settings.database,
                        settings.login,
                        settings.api_key,
                        {},
                    )
                if not uid:
                    raise _http_error("XML-RPC authenticate", 401)
                self._uid = uid
            kwargs = {"context": CONTEXT, **params}
            args = [kwargs.pop("domain")] if method == "search_read" else []
            with rpc_proxy(
                f"{settings.url}/xmlrpc/2/object", settings.timeout, self.database_headers
            ) as target:
                return target.execute_kw(
                    settings.database,
                    self._uid,
                    settings.api_key,
                    model,
                    method,
                    args,
                    kwargs,
                )
        except rpc.ProtocolError as exc:
            raise _http_error(f"{model}.{method}", exc.errcode) from None
        except rpc.Fault:
            raise OdooError(
                f"{model}.{method}: Odoo XML-RPC fault; check access and field map"
            ) from None
