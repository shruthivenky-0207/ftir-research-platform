"""Checksum and key-building helpers (pure functions, unit-tested offline)."""

from __future__ import annotations

import base64
import hashlib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from typing import BinaryIO

CHUNK = 8 * 1024 * 1024


def hash_stream(stream: BinaryIO | Iterable[bytes]) -> tuple[str, str, int]:
    """Return (sha256_hex, md5_hex, n_bytes) for a file object or an iterable of chunks."""
    sha, md5, n = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
    chunks: Iterator[bytes] = (
        iter(lambda: stream.read(CHUNK), b"") if hasattr(stream, "read") else iter(stream)
    )
    for chunk in chunks:
        sha.update(chunk)
        md5.update(chunk)
        n += len(chunk)
    return sha.hexdigest(), md5.hexdigest(), n


def sha256_hex_to_b64(hex_digest: str) -> str:
    """S3 x-amz-checksum-sha256 wants base64 of the raw digest."""
    return base64.b64encode(bytes.fromhex(hex_digest)).decode()


def safe_component(name: str) -> str:
    """Drive names may contain '/', which would create a fake S3 'directory'."""
    return name.replace("/", "∕")  # DIVISION SLASH, visually identical, recorded in manifest


def build_key(prefix: str, rel_path_parts: list[str]) -> str:
    return prefix.rstrip("/") + "/" + "/".join(safe_component(p) for p in rel_path_parts)


def duplicate_groups(rows: list[dict], field: str) -> dict[str, list[dict]]:
    """Group rows by a field; return only groups with >1 member (empty values ignored)."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get(field):
            groups[r[field]].append(r)
    return {k: v for k, v in groups.items() if len(v) > 1}
