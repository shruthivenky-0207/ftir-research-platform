"""Locate the CURRENT Gold dashboard bundle (built by databricks/gold_v2_job.py from Gold tables).

Resolution order:
  1. FTIR_GOLD_BUNDLE_DIR  - an already-extracted bundle folder (local development)
  2. CURRENT.json in the Gold dashboard volume -> ONE .tar archive (SHA-256 checked) -> extracted under
     FTIR_GOLD_CACHE: read through the FUSE mount on Databricks compute, or the Files API in a Databricks App
A bundle folder holds data/ (Gavin dashboard layout) and enhancements/ (lab-explorer files). Read-only.
"""

from __future__ import annotations

import hashlib
import json
import os
import tarfile
from pathlib import Path

VOLUME = os.environ.get("FTIR_GOLD_VOLUME", "/Volumes/workspace/ftir_gold/dashboard")


def _complete(p: Path) -> bool:
    return (p / "data/.cache/particles.parquet").exists() and (p / "enhancements").is_dir()


def ensure_bundle() -> tuple[Path, dict]:
    local = os.environ.get("FTIR_GOLD_BUNDLE_DIR")
    if local:
        p = Path(local)
        info = (
            json.loads((p / "CURRENT.json").read_text())
            if (p / "CURRENT.json").exists()
            else {"bundle": str(p)}
        )
        if not _complete(p):
            raise FileNotFoundError(f"incomplete Gold bundle at {p}")
        return p, info
    cur = Path(VOLUME) / "CURRENT.json"
    mounted = (
        cur.exists()
    )  # FUSE-mounted volume (Databricks compute); else Files API (Databricks App)
    if mounted:
        info = json.loads(cur.read_text())
    else:
        from databricks.sdk import WorkspaceClient  # app service principal, read-only

        w = WorkspaceClient()
        info = json.loads(w.files.download(f"{VOLUME}/CURRENT.json").contents.read())
    dest = Path(os.environ.get("FTIR_GOLD_CACHE", "/tmp/ftir_gold")) / info["run_tag"]  # noqa: S108
    if not _complete(dest):
        dest.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tar.part")
        src = open(info["archive"], "rb") if mounted else w.files.download(info["archive"]).contents  # noqa: SIM115
        digest = hashlib.sha256()
        with src, tmp.open("wb") as out:
            while chunk := src.read(8 * 1024 * 1024):
                digest.update(chunk)
                out.write(chunk)
        if info.get("archive_sha256") and digest.hexdigest() != info["archive_sha256"]:
            tmp.unlink()
            raise ValueError("Gold bundle archive checksum mismatch")
        with tarfile.open(tmp) as tf:
            tf.extractall(dest, filter="data")  # rejects absolute paths / traversal
        tmp.unlink()
    return dest, info
