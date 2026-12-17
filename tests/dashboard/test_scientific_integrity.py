"""Scientific integrity: raw spectra unchanged, trial Gold labelled, scopes never confused, unknowns stay unknown."""

import hashlib

import numpy as np
import pytest
from copilot.tool_registry import ToolContext, run_tool
from data import local_loader as L
from intelligence import calculation_engine as E
from intelligence.metric_registry import SCOPE_KINDS
from intelligence.scientific_context import AnalysisContext

TILE = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_raw_spectra_files_unchanged_by_full_copilot_session():
    before = _sha(L.PILOT)
    tc = ToolContext(AnalysisContext(sample_key="261008", tile_id=TILE, pixel_row=1, pixel_col=1))
    for name in ("get_qc_flags", "compare_preprocessing", "unusual", "get_spectrum"):
        run_tool(name, {}, tc)
    s = E.tile_set(TILE)
    assert not s.spectra.flags.writeable and _sha(L.PILOT) == before


def test_trial_gold_is_labelled_experimental():
    tc = ToolContext(AnalysisContext(sample_key="261008", tile_id=TILE, pixel_row=1, pixel_col=1))
    ev = run_tool("get_processing_history", {}, tc)
    assert "trial Gold pilot" in ev.answer and "not approved" in ev.answer
    assert "not laboratory-approved" in SCOPE_KINDS["TRIAL_GOLD"]


def test_global_and_local_counts_are_labelled_separately():
    tc = ToolContext(AnalysisContext(sample_key="261008", tile_id=TILE))
    full = run_tool("get_qc_summary", {"scope": "full"}, tc)
    local = run_tool("get_qc_summary", {"scope": "slice"}, tc)
    assert "Full Silver" in full.scope and "3,056,640" in full.answer
    assert "NOT representative" in local.scope and any(
        "do not generalise" in c for c in local.caveats
    )


def test_pixel_counts_never_presented_as_particles():
    tc = ToolContext(AnalysisContext(sample_key="261008", tile_id=TILE))
    ev = run_tool("get_scientific_limitations", {"topic": "particles"}, tc)
    assert "Pixel counts are not particle counts" in ev.answer


def test_unknown_values_not_filled():
    r = E.registry().get("261009")
    inst = [f for f in r.facts if f.field.startswith("Acquisition date, instrument")]
    assert inst and inst[0].status.startswith(
        "not recorded"
    )  # no local OPUS file -> not shown, not guessed


@pytest.mark.parametrize("q", ["How many spectra failed quality checks across the whole dataset?"])
def test_historical_metrics_cite_phase4_source(q):
    from copilot.assistant import answer

    r = answer(q, ToolContext(AnalysisContext(sample_key="261008", tile_id=TILE)))
    assert "phase4_silver_profile.json" in " ".join(r.evidence[0].sources)


def test_exported_comparison_carries_scope_and_ids():
    from views.spectral_explorer import export_csv

    s = E.tile_set(TILE)
    data = export_csv(s, {"kind": "pilot"}, [("Row 0 · Column 0", s.spectra[0])], [("Row 0 · Column 0", str(s.meta.spectrum_id[0]))],
                      (1200.0, 4000.0)).decode()  # fmt: skip
    head = "\n".join(line for line in data.splitlines() if line.startswith("#"))
    assert (
        "metric registry" in head
        and str(s.meta.spectrum_id[0]) in head
        and "not representative" in head
    )
    assert "NOT a polymer identification" in head
    body = np.loadtxt(data.splitlines()[len(head.splitlines()) + 1 :], delimiter=",")
    assert np.allclose(body[:, 1], np.asarray(s.spectra[0], float), equal_nan=True)
