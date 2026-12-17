"""[16][20] Failed-batch recovery and no-unapproved-cloud-compute guarantees."""

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from deltalake import DeltaTable

from ftir_platform.gold.configuration import VARIANTS
from ftir_platform.gold.store import GoldStore

from .test_idempotency import PILOT, counts, runner, small_input  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
PHASE4_START = datetime(2026, 11, 10, 7, 30, 50, tzinfo=UTC)


@pytest.mark.skipif(not PILOT.exists(), reason="pilot not built")
def test_16_crash_then_resume_is_safe(small_input, tmp_path):  # noqa: F811
    g = runner()
    store = GoldStore(tmp_path / "r")
    crash = g.run(str(small_input), VARIANTS["C_asls_l2"], store, chunk=128, fail_after_chunks=2)
    assert crash["status"] == "FAILED" and "SIMULATED" in crash["error_summary"]
    cov = store.committed_coverage(VARIANTS["C_asls_l2"].config_id)
    assert cov["committed_runs"] == 0  # a failed run never looks complete
    resume = g.run(str(small_input), VARIANTS["C_asls_l2"], store, chunk=128)
    assert resume["status"] == "COMMITTED" and resume["todo"] < crash["n_input"]
    ref = GoldStore(tmp_path / "ref")
    g.run(str(small_input), VARIANTS["C_asls_l2"], ref, chunk=128)
    assert counts(tmp_path / "r") == counts(tmp_path / "ref")
    a = (
        DeltaTable(f"{tmp_path}/r/gold_preprocessed_spectra")
        .to_pandas()
        .set_index("spectrum_id")
        .sort_index()
    )
    b = (
        DeltaTable(f"{tmp_path}/ref/gold_preprocessed_spectra")
        .to_pandas()
        .set_index("spectrum_id")
        .sort_index()
    )
    assert all((x == y).all() for x, y in zip(a.intensity, b.intensity, strict=True))


def test_20a_runner_refuses_s3_without_approval():
    p = subprocess.run([sys.executable, str(ROOT / "scripts/gold_run_preprocessing.py"), "--input", "x",
                        "--variant", "C_asls_l2", "--store", "s3://qsd-ftir-gold/gold"],
                       capture_output=True, text=True)  # fmt: skip
    assert p.returncode != 0 and "approval" in (p.stderr + p.stdout)


@pytest.mark.cloud
def test_20b_no_databricks_runs_started_during_phase4():
    out = subprocess.run(["databricks", "jobs", "list-runs", "--limit", "25", "-o", "json",
                          "--profile", "HOUSE_OF_MINDS_FREE"], capture_output=True, text=True, check=True)  # fmt: skip
    runs = json.loads(out.stdout or "[]")
    started = [r for r in runs if r.get("start_time", 0) / 1000 >= PHASE4_START.timestamp()]
    assert started == [], [r.get("run_name") for r in started]
