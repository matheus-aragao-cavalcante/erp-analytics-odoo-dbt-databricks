"""Atomic local high-water marks, one cursor per landed Odoo table."""

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .values import timestamp


@dataclass(frozen=True, order=True)
class Cursor:
    write_date: datetime
    id: int

    def __post_init__(self) -> None:
        if self.write_date.tzinfo is not None or type(self.id) is not int or self.id < 0:
            raise ValueError("Watermarks require a naive UTC datetime and a nonnegative integer ID")


class Watermarks:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def lock(self) -> Iterator[None]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a+b") as handle:
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError(
                    "Could not lock Odoo state; check for another extraction"
                ) from exc
            # Closing the handle releases the advisory lock on both platforms.
            yield

    def read(self) -> dict[str, Cursor]:
        try:
            content = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        return {
            table: Cursor(timestamp(value["write_date"]), value["id"])
            for table, value in json.loads(content).items()
        }

    def write(self, state: dict[str, Cursor]) -> None:
        payload = {
            table: {"write_date": cursor.write_date.isoformat(), "id": cursor.id}
            for table, cursor in sorted(state.items())
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        ) as handle:
            temp = Path(handle.name)
            try:
                json.dump(payload, handle, indent=2)
                handle.write("\n")
                handle.close()
                temp.replace(self.path)
            finally:
                temp.unlink(missing_ok=True)
