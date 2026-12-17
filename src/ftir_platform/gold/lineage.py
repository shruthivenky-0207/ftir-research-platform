"""Gold lineage: every Gold row carries its full chain back to the original Drive file.

Gold spectrum -> Silver spectrum_id (spectra@version) -> source_sha256 / bronze_path / pixel ->
Silver opus_tiles@version (drive_file_id, s3_version_id, phase2_sha256_match) -> Bronze object
(s3://qsd-ftir-bronze/raw/ftir_samples/<bronze_path>, version id) -> Google Drive file id.
"""

from __future__ import annotations

import pandas as pd

BRONZE_URI = "s3://qsd-ftir-bronze/raw/ftir_samples/"
LINEAGE_COLUMNS = [
    "spectrum_id", "source_sha256", "bronze_path", "bronze_uri", "pixel_index", "pixel_row",
    "pixel_col", "sample_id", "region_id", "silver_spectra_version", "silver_tiles_version",
    "drive_file_id", "s3_version_id", "phase2_sha256_match",
]  # fmt: skip


def attach_lineage(spectra: pd.DataFrame, tiles: pd.DataFrame, silver_spectra_version: int,
                   silver_tiles_version: int) -> pd.DataFrame:  # fmt: skip
    """spectra: rows with spectrum_id, source_sha256, bronze_path, pixel_*; tiles: opus_tiles."""
    t = tiles[["source_sha256", "drive_file_id", "s3_version_id", "phase2_sha256_match"]]
    out = spectra.merge(t, on="source_sha256", how="left", validate="many_to_one")
    if out["drive_file_id"].isna().any():
        raise ValueError("lineage incomplete: spectra without a Silver opus_tiles row")
    parts = out["bronze_path"].str.split("/")
    out["sample_id"] = parts.str[0]
    out["region_id"] = parts.str[1]
    out["bronze_uri"] = BRONZE_URI + out["bronze_path"]
    out["silver_spectra_version"] = silver_spectra_version
    out["silver_tiles_version"] = silver_tiles_version
    return out
