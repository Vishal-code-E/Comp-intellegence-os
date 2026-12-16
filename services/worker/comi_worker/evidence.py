"""Content-addressed evidence storage (Section 03 "Evidence storage").

Local filesystem implementation for development; an S3/R2 implementation
with encryption and lifecycle rules is a later step. Only changed evidence
and baselines are stored (MON-06)."""

from __future__ import annotations

import gzip
import hashlib
import os
from pathlib import Path
from typing import Protocol


class EvidenceStore(Protocol):
    def put(self, data: bytes) -> str: ...
    def get(self, ref: str) -> bytes: ...


class LocalEvidenceStore:
    scheme = "local://sha256/"

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)

    def _path(self, digest: str) -> Path:
        return self.root / digest[:2] / f"{digest}.gz"

    def put(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        path = self._path(digest)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(data))
            tmp.replace(path)
        return self.scheme + digest

    def get(self, ref: str) -> bytes:
        if not ref.startswith(self.scheme):
            raise ValueError(f"unsupported evidence ref {ref}")
        return gzip.decompress(self._path(ref[len(self.scheme):]).read_bytes())
