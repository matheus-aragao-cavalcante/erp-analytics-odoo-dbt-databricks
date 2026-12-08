"""Environment-backed settings loaded only by the commands that need them."""

import os
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class OdooSettings:
    url: str
    database: str
    api_key: str = field(repr=False)
    version: int = 20
    protocol: str = "json2"
    timeout: int = 30
    login: str = ""

    def __post_init__(self) -> None:
        parts = urlsplit(self.url)
        if not parts.hostname or parts.username or parts.query or parts.fragment:
            raise ValueError(
                "ODOO_URL must be a server URL without credentials or query parameters"
            )
        if parts.scheme != "https" and (
            parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("ODOO_URL must use HTTPS except on loopback")
        if not self.database or not self.api_key:
            raise ValueError("Set ODOO_DB and ODOO_API_KEY")
        if self.version not in {17, 18, 19, 20}:
            raise ValueError("ODOO_VERSION must be 17, 18, 19, or 20")
        if self.protocol not in {"json2", "xmlrpc"}:
            raise ValueError("ODOO_PROTOCOL must be json2 or xmlrpc")
        if self.protocol == "json2" and self.version < 19:
            raise ValueError("Odoo 17/18 require ODOO_PROTOCOL=xmlrpc")
        if self.protocol == "xmlrpc" and not self.login:
            raise ValueError("Set ODOO_LOGIN for deprecated XML-RPC authentication")
        if self.timeout < 1:
            raise ValueError("ODOO_TIMEOUT_SECONDS must be positive")

    @classmethod
    def from_env(cls) -> "OdooSettings":
        return cls(
            url=os.environ.get("ODOO_URL", "").rstrip("/"),
            database=os.environ.get("ODOO_DB", ""),
            api_key=os.environ.get("ODOO_API_KEY", ""),
            version=int(os.environ.get("ODOO_VERSION", "20")),
            protocol=os.environ.get("ODOO_PROTOCOL", "json2"),
            timeout=int(os.environ.get("ODOO_TIMEOUT_SECONDS", "30")),
            login=os.environ.get("ODOO_LOGIN", ""),
        )

    @property
    def state_path(self) -> Path:
        identity = sha256(f"{self.url.rstrip('/')}\0{self.database}".encode()).hexdigest()
        return Path(os.environ.get("STATE_DIR", "data/state")) / f"odoo-{identity}.json"


def landing_dir() -> Path:
    return Path(os.environ.get("LANDING_DIR", "data/landing"))
