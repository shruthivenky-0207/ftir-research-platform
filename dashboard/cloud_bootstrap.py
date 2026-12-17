"""Databricks App ONLY: copy the dashboard data bundle from a Unity Catalog volume to local disk.

Imported by app.py only when FTIR_BUNDLE_VOLUME is set (it is set in app.yaml, never locally), so the
local dashboard never imports any cloud SDK. Uses the app's own service principal (Files API, read-only).
"""

from __future__ import annotations

import os
from pathlib import Path

REQUIRED = ("pilot_silver.parquet", "population_qc.parquet", "silver_tiles_v4.parquet",
            "phase4_silver_profile.json", "gold_runs.parquet")  # fmt: skip
OPTIONAL = tuple(
    f"gold_pilot_part{i}.parquet" for i in range(4)
)  # Gold pilot; app degrades gracefully


def ensure_bundle() -> Path:
    vol = os.environ["FTIR_BUNDLE_VOLUME"].rstrip("/")
    dest = Path(os.environ.get("FTIR_BUNDLE_DIR", "/tmp/ftir_bundle"))  # noqa: S108
    dest.mkdir(parents=True, exist_ok=True)
    missing = [f for f in REQUIRED + OPTIONAL if not (dest / f).exists()]
    if missing:
        from databricks.sdk import WorkspaceClient

        w = WorkspaceClient()
        for f in missing:
            tmp = dest / (f + ".part")
            try:
                with w.files.download(f"{vol}/{f}").contents as src, tmp.open("wb") as out:
                    while chunk := src.read(8 * 1024 * 1024):
                        out.write(chunk)
                tmp.rename(dest / f)
            except Exception:
                tmp.unlink(missing_ok=True)
                if f in REQUIRED:
                    raise
    os.environ["FTIR_BUNDLE_DIR"] = str(dest)
    return dest
