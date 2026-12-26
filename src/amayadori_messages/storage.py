"""Content-addressed immutable raw .eml.gz archive and SHA-256 attachment store."""

from __future__ import annotations

import gzip
import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class StoredRawBlob:
    sha256: str
    rel_path: str
    byte_size: int
    compressed_size: int


@dataclass
class StoredAttachment:
    sha256: str
    rel_path: str
    byte_size: int


_MAX_RAW_EML_BYTES = 64 * 1024 * 1024


class BlobStore:
    def __init__(self, raw_dir: Path, attachments_dir: Path) -> None:
        self.raw_dir = raw_dir
        self.attachments_dir = attachments_dir
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.attachments_dir.mkdir(parents=True, exist_ok=True)

    def _sharded_rel(self, digest: str, suffix: str = "") -> str:
        return f"{digest[:2]}/{digest[2:4]}/{digest}{suffix}"

    def save_raw_eml(self, raw_bytes: bytes) -> StoredRawBlob:
        digest = hashlib.sha256(raw_bytes).hexdigest()
        rel = self._sharded_rel(digest, ".eml.gz")
        target = self.raw_dir / rel
        if target.exists():
            return StoredRawBlob(
                sha256=digest,
                rel_path=rel,
                byte_size=len(raw_bytes),
                compressed_size=target.stat().st_size,
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        compressed = gzip.compress(raw_bytes, compresslevel=6)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(compressed)
        tmp.replace(target)
        return StoredRawBlob(
            sha256=digest,
            rel_path=rel,
            byte_size=len(raw_bytes),
            compressed_size=len(compressed),
        )

    def read_raw_eml(self, rel_path: str, *, max_bytes: int = _MAX_RAW_EML_BYTES) -> bytes:
        target = (self.raw_dir / rel_path).resolve()
        if not target.is_relative_to(self.raw_dir.resolve()):
            raise ValueError("Invalid raw blob path")
        chunks: list[bytes] = []
        total = 0
        with gzip.open(target, "rb") as gz:
            while True:
                block = gz.read(65536)
                if not block:
                    break
                total += len(block)
                if total > max_bytes:
                    raise ValueError("Raw email exceeds maximum allowed decompressed size")
                chunks.append(block)
        return b"".join(chunks)

    def save_attachment(self, data: bytes) -> StoredAttachment:
        digest = hashlib.sha256(data).hexdigest()
        rel = self._sharded_rel(digest)
        target = self.attachments_dir / rel
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(target)
        return StoredAttachment(sha256=digest, rel_path=rel, byte_size=len(data))

    def attachment_path(self, rel_path: str) -> Path:
        target = (self.attachments_dir / rel_path).resolve()
        if not target.is_relative_to(self.attachments_dir.resolve()):
            raise ValueError("Invalid attachment path")
        return target
