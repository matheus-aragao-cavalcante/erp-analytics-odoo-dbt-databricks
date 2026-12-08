"""Local Parquet files and immutable Unity Catalog Volume uploads."""

import hashlib
import os
import re
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO

import pyarrow as pa
import pyarrow.parquet as pq

from .schemas import SCHEMAS

_CHUNK_SIZE = 1024 * 1024
_SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


def segment(value: str) -> str:
    if not _SEGMENT.fullmatch(value):
        raise ValueError(f"Invalid landing path component: {value!r}")
    return value


class LocalLanding:
    def __init__(self, root: Path, source: str = "odoo"):
        self.root = root / segment(source)

    def write(self, table: str, batch_id: str, data: pa.Table) -> Path:
        return self.write_batches(table, batch_id, [data])

    def write_batches(self, table: str, batch_id: str, batches: Iterable[pa.Table]) -> Path:
        path = self.root / segment(table) / f"{segment(batch_id)}.parquet"
        schema = SCHEMAS[table]
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
            temp = Path(handle.name)
        try:
            with pq.ParquetWriter(temp, schema, compression="zstd") as writer:
                for batch in batches:
                    if not batch.schema.equals(schema):
                        raise ValueError(f"{table}: unexpected Parquet schema")
                    writer.write_table(batch)
            try:
                # Publish the completed file atomically without replacing a committed batch.
                os.link(temp, path)
            except FileExistsError:
                if not pq.read_table(path).equals(pq.read_table(temp)):
                    raise ValueError(f"Landing batch already exists with different rows: {path}")
        finally:
            temp.unlink(missing_ok=True)
        return path

    def files(self, batch_id: str | None = None) -> list[Path]:
        pattern = "*.parquet" if batch_id is None else f"{segment(batch_id)}.parquet"
        return sorted(
            path
            for table in SCHEMAS
            for path in (self.root / table).glob(pattern)
            if path.is_file()
        )


class VolumeLanding:
    def __init__(self, workspace, catalog: str, schema: str, source: str = "odoo"):
        self.files = workspace.files
        self.root = f"/Volumes/{segment(catalog)}/{segment(schema)}_raw/landing/{segment(source)}"

    @classmethod
    def from_env(cls) -> "VolumeLanding":
        from databricks.sdk import WorkspaceClient

        host = os.environ.get("DATABRICKS_HOST")
        token = os.environ.get("DATABRICKS_TOKEN")
        if not host or not token:
            raise ValueError("Set DATABRICKS_HOST and DATABRICKS_TOKEN for Volume uploads")
        return cls(
            WorkspaceClient(host=host, token=token, auth_type="pat"),
            os.environ.get("DATABRICKS_CATALOG", "workspace"),
            os.environ.get("DATABRICKS_SCHEMA", "erp_analytics"),
        )

    def upload(self, path: Path) -> str:
        from databricks.sdk.errors import AlreadyExists, ResourceAlreadyExists

        directory = f"{self.root}/{segment(path.parent.name)}"
        target = f"{directory}/{segment(path.name)}"
        self.files.create_directory(directory)
        try:
            self.files.upload_from(target, str(path), overwrite=False)
        except (AlreadyExists, ResourceAlreadyExists):
            # A repeated upload is safe only if the existing immutable file matches.
            remote = self.files.download(target).contents
            if remote is None:
                raise RuntimeError(f"Volume file could not be read: {target}")
            with remote, path.open("rb") as local:
                if _fingerprint(remote) != _fingerprint(local):
                    raise ValueError(f"Volume batch already exists with different bytes: {target}")
        return target


def _fingerprint(stream: BinaryIO) -> tuple[int, str]:
    """Size and SHA-256 of a stream read to EOF.

    Each stream gets its own read loop because a download stream may return fewer
    bytes than requested before it is exhausted.
    """
    digest = hashlib.sha256()
    size = 0
    while chunk := stream.read(_CHUNK_SIZE):
        digest.update(chunk)
        size += len(chunk)
    return size, digest.hexdigest()
