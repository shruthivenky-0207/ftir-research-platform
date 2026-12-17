"""Research Copilot: context retrieval, tool selection, exact evidence, citations, the 20 required questions."""

import pytest
from copilot.assistant import answer
from copilot.intent_router import route
from copilot.tool_registry import SUGGESTED, TOOLS, ToolContext, run_tool
from intelligence import calculation_engine as E
from intelligence.scientific_context import AnalysisContext, SpectrumRef

from ftir_platform.gold.configuration import QCConfig

TILE = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"


def tc(**kw):
    base = dict(sample_key="261008", tile_id=TILE, pixel_row=12, pixel_col=24)
    base.update(kw)
    return ToolContext(AnalysisContext(**base))


@pytest.mark.parametrize("q", SUGGESTED)
def test_all_20_required_questions_answer_from_tools(q):
    r = answer(q, tc(comparison=(SpectrumRef(TILE, 3, 3),)))
    assert r.evidence and all(e.status in ("ok", "unsupported") for e in r.evidence), [
        (e.tool, e.answer) for e in r.evidence
    ]
    assert r.text and not r.validator_notes


def test_pixel_context_uses_exact_pixel_flags():
    cfg = QCConfig()
    status, flags, _ = E.tile_qc(TILE, cfg)
    s = E.tile_set(TILE)
    i = next(i for i, f in enumerate(flags) if f)
    row, col = int(s.meta.pixel_row[i]), int(s.meta.pixel_col[i])
    ev = run_tool("get_qc_flags", {}, tc(pixel_row=row, pixel_col=col))
    assert f"Row {row} · Column {col}" in ev.answer and status[i] in ev.answer
    assert {r["Rule"] for r in ev.rows if r["Triggered"] == "YES"} == set(flags[i])


def test_context_change_changes_answer():
    a = run_tool("get_spectrum", {}, tc(pixel_row=0, pixel_col=0)).answer
    b = run_tool("get_spectrum", {}, tc(pixel_row=31, pixel_col=31)).answer
    assert "Row 0 · Column 0" in a and "Row 31 · Column 31" in b and a != b


def test_missing_pixel_context_asks_for_selection():
    ev = run_tool("get_qc_flags", {}, tc(pixel_row=None, pixel_col=None))
    assert ev.status == "needs_context" and "No pixel is selected" in ev.answer


def test_metric_explanation_matches_registry_and_quality_page_numbers():
    status = E.tile_qc(TILE, QCConfig())[0]
    c = E.status_counts(status)
    ev = run_tool("explain_metric", {"metric_id": "qc_warning_rate", "scope": "tile"}, tc())
    assert f"({c['WARNING']:,} / 1,024) × 100" in ev.answer and ev.metric.numerator == c["WARNING"]
    assert any(r["Part"] == "Formula" for r in ev.rows)


def test_worst_tile_uses_documented_metric_and_full_scope():
    ev = run_tool("rank_tiles", {"by": "WARNING"}, tc())
    t = E.population_tile_qc(QCConfig())
    best = t.sort_values(["WARNING", "source_sha256"], ascending=[False, True]).iloc[0]
    assert best.tile_file in ev.answer and "2,985" in ev.answer and "Full Silver" in ev.scope


def test_sample_metadata_and_id_explanation():
    ev = run_tool("explain_sample_id", {"sample_key": "261005"}, tc())
    assert "not** interpreted as a date" in ev.answer and "Owytee" in ev.answer
    assert run_tool("get_sample_metadata", {"sample_key": "nope"}, tc()).status == "needs_context"


def test_document_search_citations_point_to_real_lines():
    ev = run_tool("search_local_reports", {"query": "water vapour reference spectrum"}, tc())
    assert ev.citations
    c = ev.citations[0]
    lo, hi = (int(x) for x in c["lines"].split("–"))
    text = "\n".join((E.ROOT / c["file"]).read_text().splitlines()[lo - 1 : hi]).lower()
    assert "vapour" in text


def test_next_steps_cites_decision_package_table():
    ev = run_tool("get_scientific_limitations", {"topic": "next_steps"}, tc())
    assert len(ev.rows) == 7 and "phase4_lab_decision_package.md" in ev.sources[0]


def test_router_tool_selection():
    assert route("Why was this pixel flagged?").calls[0][0] == "get_qc_flags"
    assert route("Which tile has the most QC warnings?").calls[0][0] == "rank_tiles"
    assert route("Where did this spectrum come from?").calls[0][0] == "get_data_provenance"
    assert route("tell me about the water vapour flag").calls[0][0] == "search_local_reports"


def test_every_tool_registered_once_with_validation():
    assert len(TOOLS) >= 15
    assert run_tool("calculate_metric", {"metric_id": "made_up"}, tc()).status == "needs_context"
    assert run_tool("get_qc_flags", {"row": "1; rm -rf /"}, tc()).status == "needs_context"
