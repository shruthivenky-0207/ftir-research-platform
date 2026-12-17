"""Copilot Phase 6C questions: routed to validated tools, numbers equal the module computations, no unsupported claims."""

import numpy as np
import pytest
from copilot import response_validator
from copilot.assistant import answer
from copilot.intent_router import route
from copilot.tool_registry import INVESTIGATION, ToolContext, run_tool
from intelligence import calculation_engine as E
from intelligence import hyperspectral as H
from intelligence.scientific_context import AnalysisContext

TILE = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"


def tc(**kw):
    return ToolContext(
        AnalysisContext(
            **{
                "sample_key": "261008",
                "tile_id": TILE,
                "pixel_row": 7,
                "pixel_col": 28,
                "roi": (0, 7, 0, 7),
                **kw,
            }
        )
    )


@pytest.mark.parametrize("q", INVESTIGATION)
def test_all_investigation_questions_answer_from_tools(q):
    r = answer(q, tc())
    assert all(e.status == "ok" for e in r.evidence), [(e.tool, e.answer) for e in r.evidence]
    assert not r.validator_notes and not response_validator.POLYMER_TERMS.search(r.text)


def test_routes():
    assert route("Why is this pixel unusual?").calls[0][0] == "explain_anomaly"
    assert route("Show the five most anomalous pixels.").calls == [("top_anomalies", {"n": 5})]
    assert route("How many spectra would a QC threshold of 2.0 exclude?").calls == [
        ("threshold_impact", {"threshold": 2.0})
    ]
    assert route("Did smoothing alter important peaks?").calls[0][0] == "smoothing_effect"


def test_top_anomalies_match_module_ranking():
    R = E.tile_anomaly(TILE, "robust")
    s = E.tile_set(TILE)
    ev = run_tool("top_anomalies", {"n": 5}, tc())
    expect = [
        f"Row {int(s.meta.pixel_row[i])} · Column {int(s.meta.pixel_col[i])}"
        for i in R.ranking()[:5]
    ]
    assert [r["Pixel"] for r in ev.rows] == expect


def test_neighbour_answer_matches_module():
    s = E.tile_set(TILE)
    i = E.pixel_index(s, 7, 28)
    nb, _ = H.neighbourhood(s, 7, 28, 3)
    c = H.compare_to_group(s, i, nb)
    ev = run_tool("neighbour_comparison", {}, tc())
    assert f"{c['rms_diff']:.4f}" in ev.answer and f"{c['max_at_cm1']:,.1f}" in ev.answer


def test_roi_missing_context_asks_for_box():
    ev = run_tool("roi_vs_tile", {}, tc(roi=None))
    assert ev.status == "needs_context" and "Draw a box" in ev.answer


def test_anomaly_answer_is_not_a_probability_or_identification():
    ev = run_tool("explain_anomaly", {}, tc())
    assert any("not probabilities" in c for c in ev.caveats)
    assert "probability" not in ev.answer.lower() and "%" not in ev.answer.split("contributions")[0]


def test_threshold_impact_tile_exact_and_full_scope_honest():
    ev = run_tool("threshold_impact", {"threshold": 2.0}, tc())
    st = E.tile_qc(TILE, tc().ctx.qc_config.__class__(high_ab_threshold=2.0))[0]
    assert f"**{E.status_counts(st)['WARNING']:,}** flagged for caution" in ev.answer
    assert "exact only at 2.5" in ev.answer and "890,441" in ev.answer


def test_shared_state_drives_copilot_parameters():
    a = run_tool("top_anomalies", {"n": 3}, tc(anomaly_method="pca"))
    b = run_tool("top_anomalies", {"n": 3}, tc(anomaly_method="spatial"))
    assert "PCA reconstruction error".lower() in a.answer.lower() and "spatial" in b.answer.lower()
    assert np.isfinite(float(a.rows[0]["Score"]))
