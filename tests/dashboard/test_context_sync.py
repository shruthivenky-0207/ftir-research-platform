"""Linked interactions in the real app (AppTest): sample/tile/pixel changes propagate to context and copilot."""

import pytest
from conftest import DASH
from streamlit.testing.v1 import AppTest

TILE_A = "eb4f09c680ad5f1718a7ab97b88a1e46e75b10cdc2abb938e718f7d59a611c93"  # 261008 reg4 tile 7


def _app(page="Hyperspectral Imaging"):
    at = AppTest.from_file(str(DASH / "app.py"), default_timeout=120)
    at.session_state["page"] = page
    at.run()
    assert not at.exception, [str(e.value) for e in at.exception]
    return at


def test_pixel_selection_updates_context_and_copilot():
    at = _app()
    at.number_input(key="pix_row").set_value(7)
    at.number_input(key="pix_col").set_value(9)
    at.run()
    ctx = at.session_state["analysis_ctx"]
    assert (ctx.pixel_row, ctx.pixel_col) == (7, 9)
    at.text_input(key="cp_spatial_input").input("Why was this pixel flagged?").run()
    r = at.session_state["copilot_history"][-1]
    assert "Row 7 · Column 9" in r.text and r.context["pixel_row"] == 7


def test_tile_change_updates_context():
    at = _app()
    first = at.session_state["analysis_ctx"].tile_id
    from data import local_loader as L

    idx = L.pilot_index()
    reg = at.session_state["f_region"]
    other = [x for x in idx[idx.region == reg].source_sha256.unique() if x != first][0]
    at.session_state["f_tile"] = other
    at.run()
    assert at.session_state["analysis_ctx"].tile_id == other


def test_sample_change_updates_context():
    at = _app()
    cur = at.session_state["f_sample"]
    other = "261009_RN0706-11_Rep1" if cur.startswith("261008") else "261008_RN0706-5_Rep1"
    at.session_state["f_sample"] = other
    at.run()
    ctx = at.session_state["analysis_ctx"]
    assert ctx.sample_key == other.split("_")[0] and at.session_state["f_sample"] == other


def test_open_tile_action_navigates_and_selects(monkeypatch):
    """Copilot 'Open this pixel' action: sets sample/region/tile/pixel and the page (runs as a callback)."""
    from types import SimpleNamespace

    from components import linked_selection as ls

    fake = SimpleNamespace(session_state={})
    monkeypatch.setattr(ls, "st", fake)
    monkeypatch.setitem(ls.PAGE_KEYS, "spatial", "Hyperspectral Imaging")
    ls.run_action({"type": "open_pixel", "tile_id": TILE_A, "row": 3, "col": 4, "label": "x"})
    ss = fake.session_state
    assert (
        ss["f_tile"] == TILE_A
        and ss["f_sample"] == "261008_RN0706-5_Rep1"
        and ss["f_region"] == "RN0706-5_Rep1_reg4"
    )
    assert (ss["pix_row"], ss["pix_col"]) == (3, 4) and ss["page"] == "Hyperspectral Imaging"
    fake.session_state.clear()
    ls.open_tile("0" * 64)  # not in the local slice -> message, no navigation
    assert "nav_message" in fake.session_state and "f_tile" not in fake.session_state


def test_quality_sliders_flow_into_context_thresholds():
    at = _app("Spectral Quality")
    at.slider[0].set_value(2.0).run()
    assert at.session_state["analysis_ctx"].high_ab == pytest.approx(2.0)


def test_map_click_selects_pixel(monkeypatch):
    from types import SimpleNamespace

    from components import linked_selection as ls

    fake = SimpleNamespace(session_state={"sp_map": {"selection": {"points": [{"x": 11, "y": 4}]}}})
    monkeypatch.setattr(ls, "st", fake)
    ls.on_map_select("sp_map")
    assert (fake.session_state["pix_row"], fake.session_state["pix_col"]) == (4, 11)
