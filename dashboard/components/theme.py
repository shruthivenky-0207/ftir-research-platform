"""Visual theme + plain-language vocabulary for the FTIR Lab Explorer.

Every label a researcher sees comes from here, so wording stays consistent and free of jargon.
"""

from __future__ import annotations

import re

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# ----------------------------------------------------------------------------- colours
# Design system: deep scientific navy, scientific teal accent, indigo secondary, cool off-white ground.
GROUND, SURFACE, INK, MUTED, RULE = "#f8fafc", "#ffffff", "#0b1728", "#5b6b7f", "#e2e8f0"
NAVY, TEAL, INDIGO_2 = "#0b1728", "#0891b2", "#6366f1"
FLUORO, RIVER = TEAL, "#0e7490"  # kept names for existing callers
INDIGO, CORAL, AMBER, VIOLET, SKY, ROSE, LIME = (
    "#4f46e5", "#e11d48", "#d97706", "#7c3aed", "#0284c7", "#be185d", "#65a30d")  # fmt: skip
PALETTE = [TEAL, INDIGO_2, "#d97706", "#0f766e", "#be185d", "#0284c7", "#65a30d", "#9a3412",
           "#1e3a8a", "#db2777", "#4d7c0f", "#475569"]  # fmt: skip
STATUS_COLORS = {"Ready for analysis": "#15803d", "Usable with caution": "#b45309",
                 "Set aside (too opaque)": "#c2410c", "Unusable (no real signal)": "#b91c1c"}  # fmt: skip
# One colour per polymer, used on every page. Hue families follow the laboratory's earlier dashboard
# (Nylon amber, PE indigo, PET red ...) so figures stay recognisable across both.
POLYMER_COLORS = {
    "ABS/SAN": "#2563eb", "EVA": "#059669", "Nylon": "#d97706", "PC": "#4d7c0f", "PE": "#4f46e5",
    "PET/PBT": "#dc2626", "PMMA": "#db2777", "PP": "#ea580c", "PS": "#92400e", "PU": "#0891b2",
    "PVC": "#9d174d", "PLA": "#65a30d", "Non-plastic/Other": "#94a3b8", "Unclassified (failed)": "#cbd5e1",
}  # fmt: skip
# Sequential scale for intensity maps: navy -> teal -> pale cyan (monotonic lightness, colour-blind safe)
SEQUENTIAL = [
    [0.0, "#0b1728"],
    [0.25, "#1e3a5f"],
    [0.5, "#0e7490"],
    [0.75, "#22b8cf"],
    [1.0, "#e0f7fa"],
]

# ----------------------------------------------------------------------------- plain language
STATUS_LABELS = {"ELIGIBLE": "Ready for analysis", "WARNING": "Usable with caution",
                 "EXCLUDED": "Set aside (too opaque)", "INVALID": "Unusable (no real signal)",
                 "FAILED": "Processing failed"}  # fmt: skip
FLAG_LABELS = {
    "AB_ABOVE_2_5": "Very strong absorbance (above 2.5)",
    "AB_BELOW_NEG_0_1": "Absorbance dips below zero (background mismatch)",
    "NONFINITE_VALUES": "Missing or broken values in the measurement",
    "HIGH_AB_BANDS": "A few very strong absorption bands",
    "HIGH_AB_BROADBAND": "Absorbs strongly almost everywhere (opaque spot)",
    "NOISY_SATURATED": "Strong bands look noisy (detector at its limit)",
    "NEGATIVE_AB": "Absorbance dips below zero (background mismatch)",
    "LOW_SNR": "Weak signal compared with noise",
    "CO2_INTERFERENCE": "Carbon dioxide from the air is visible",
    "FLAT_SPECTRUM": "Completely flat line (dead detector pixel)",
    "NONFINITE": "Missing or broken values",
    "WATER_VAPOUR": "Water vapour from the air is visible",
}
CHANNEL_LABELS = {
    "absorbance": "Absorbance (how much light the sample absorbed)",
    "sample_single_channel": "Light through the sample (sample beam intensity)",
    "reference_single_channel": "Light without the sample (reference / background beam intensity)",
}
STRATUM_LABELS = {"clean": "Clean tile", "high_ab": "Tile with very strong absorbance",
                  "negative_ab": "Tile with below-zero dips", "nonfinite": "Tile containing broken pixels",
                  "random": "Randomly chosen tile"}  # fmt: skip
WAVENUMBER_AXIS = "Wavenumber (waves per centimetre, cm⁻¹)"
ABSORBANCE_UNIT = "absorbance units"

GLOSSARY = {
    "Spectrum": "A curve showing how much infrared light a tiny spot of the sample absorbs at each colour (wavenumber) of light.",
    "Wavenumber (cm⁻¹)": "The 'colour' of infrared light, counted as waves per centimetre. By convention the axis runs from high (left) to low (right).",
    "Absorbance": "How much light the spot absorbed. 0 means none; 1 means 90% absorbed; 2 means 99%; 3 means 99.9%.",
    "Sample beam / reference beam": "The instrument measures light through the sample and light through an empty area; absorbance is calculated from the two.",
    "Pixel": "One of the 1,024 tiny square spots (a 32 by 32 grid) the infrared camera measures at the same time.",
    "Tile": "One camera snapshot of 32 by 32 pixels, stored as one instrument file.",
    "Region": "A larger area of the filter that was imaged as many tiles.",
    "Focal plane array detector": "The infrared camera inside the Bruker LUMOS II microscope that records 1,024 spectra at once.",
    "Baseline": "A slow, smooth background drift under the real absorption peaks. Baseline correction removes it.",
    "Asymmetric least squares baseline": "A baseline method that fits a smooth curve hugging the bottom of the spectrum.",
    "Rubber-band baseline": "A baseline method that stretches an imaginary rubber band under the spectrum.",
    "Unit-length normalization": "Rescales each spectrum so curves of different strength can be compared by shape.",
    "Standard normal variate": "Rescales each spectrum to an average of zero and a spread of one.",
    "Peak": "A bump where the sample absorbs strongly; peaks are the fingerprint of a material.",
    "Bronze / Silver / Gold": "Project data layers: Bronze = original instrument files, Silver = checked and decoded spectra, Gold = cleaned (processed) spectra.",
    "Quality check": "Automatic rules that mark spectra that are ready, need caution, or can't be used. Nothing is ever deleted.",
    "SHA-256 fingerprint": "A unique code computed from a file's exact bytes; if a single byte changes, the code changes.",
}


def plain_flags(flags) -> list[str]:
    return [FLAG_LABELS.get(f, f.replace("_", " ").capitalize()) for f in flags]


def pixel_name(row, col) -> str:
    return f"Row {int(row)} · Column {int(col)}"


# ----------------------------------------------------------------------------- type
# Inter where installed, otherwise the platform's equivalent UI sans (no web font downloads).
SANS = "Inter, -apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
SERIF = SANS  # single family; kept for existing callers

# ----------------------------------------------------------------------------- plotly template
_tmpl = go.layout.Template()
_tmpl.layout = go.Layout(
    colorway=PALETTE,
    font=dict(family=SANS, size=13, color=INK),
    title=dict(font=dict(family=SANS, size=15, color=INK, weight=600), x=0.0, xanchor="left"),
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor=SURFACE,
    xaxis=dict(gridcolor="#eef2f6", zeroline=False, linecolor="#cbd5e1", showline=True, ticks="outside",
               tickcolor="#cbd5e1", title_font=dict(color=MUTED, size=12)),
    yaxis=dict(gridcolor="#eef2f6", zeroline=False, linecolor="#cbd5e1", showline=True, ticks="outside",
               tickcolor="#cbd5e1", title_font=dict(color=MUTED, size=12)),
    hoverlabel=dict(bgcolor=SURFACE, font=dict(family=SANS, size=12, color=INK), bordercolor="#cbd5e1"),
    legend=dict(bgcolor="rgba(0,0,0,0)", borderwidth=0, font=dict(size=12)),
    coloraxis=dict(colorscale=SEQUENTIAL),
    margin=dict(l=56, r=16, t=48, b=48),
)  # fmt: skip
pio.templates["ftir"] = _tmpl
pio.templates.default = "plotly_white+ftir"


def apply_chart_scale(presentation: bool) -> None:
    """Presentation mode: larger chart labels."""
    big = 16 if presentation else 13
    pio.templates["ftir"].layout.font.size = big
    pio.templates["ftir"].layout.title.font.size = big + 3


# ----------------------------------------------------------------------------- page styling (8 px spacing scale)
CSS = f"""
<style>
:root {{ --ground:{GROUND}; --surface:{SURFACE}; --ink:{INK}; --muted:{MUTED}; --rule:{RULE};
        --teal:{TEAL}; --indigo:{INDIGO_2}; --s1:8px; --s2:16px; --s3:24px; --s4:32px; }}
.stApp {{ background: var(--ground); color: var(--ink); font-family: {SANS}; }}
.stApp p, .stApp li, .stApp label, .stApp td, .stApp th, .stApp input, .stApp button {{ font-family: {SANS}; }}
.block-container {{ padding-top: var(--s4); padding-bottom: var(--s4); max-width: 1440px; }}
.stApp h1, .stApp h2, .stApp h3 {{ font-family: {SANS}; color: var(--ink); letter-spacing: -0.015em; }}
.stApp h2 {{ font-size: 1.75rem; font-weight: 650; margin: var(--s1) 0 var(--s1) 0; }}
.stApp h3 {{ font-size: 1.12rem; font-weight: 600; margin-top: var(--s3); }}
header[data-testid="stHeader"] {{ background: transparent; }}

section[data-testid="stSidebar"] {{ background: {NAVY}; border-right: 0; }}
section[data-testid="stSidebar"] * {{ color: #cbd5e1; }}
section[data-testid="stSidebar"] h1, section[data-testid="stSidebar"] h2, section[data-testid="stSidebar"] h3,
section[data-testid="stSidebar"] strong, section[data-testid="stSidebar"] b {{ color: #f1f5f9; }}
section[data-testid="stSidebar"] input, section[data-testid="stSidebar"] [data-baseweb="select"] *,
section[data-testid="stSidebar"] [data-baseweb="input"] * {{ color: var(--ink); }}
section[data-testid="stSidebar"] hr {{ border-color: #1e2b3f; }}
section[data-testid="stSidebar"] div[data-testid="stExpander"] details {{ background: transparent; border: 0; }}
section[data-testid="stSidebar"] div[data-testid="stExpander"] summary {{ padding: 4px 4px; background: transparent !important; }}
section[data-testid="stSidebar"] div[data-testid="stExpander"] summary:hover p {{ color: #e2e8f0; }}
section[data-testid="stSidebar"] div[data-testid="stExpander"] summary svg {{ fill: #8fa3bd; color: #8fa3bd; }}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button {{ background: transparent; border: 1px solid #1e2b3f;
        min-height: 0; padding: 4px 10px; }}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button p {{ color: #8fa3bd; font-size: 0.8rem; }}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[kind$="Active"] {{ background: var(--teal);
        border-color: var(--teal); }}
section[data-testid="stSidebar"] [data-testid="stButtonGroup"] button[kind$="Active"] p {{ color: #ffffff; font-weight: 600; }}
div[data-testid="stPopover"] > div > button, div[data-testid="stPopover"] button[data-testid="stPopoverButton"] {{
        border: 0; background: transparent; min-height: 0; padding: 2px 4px; }}
div[data-testid="stPopover"] button p {{ color: var(--teal); font-size: 0.78rem; font-weight: 600; }}
section[data-testid="stSidebar"] div[data-testid="stExpander"] summary p {{ color: #8fa3bd; font-size: 0.78rem;
        font-weight: 600; letter-spacing: 0.01em; }}
section[data-testid="stSidebar"] .stButton button {{ justify-content: flex-start; width: 100%; border: 0;
        border-radius: 6px; padding: 4px 10px; min-height: 0; font-size: 0.9rem; background: transparent; }}
section[data-testid="stSidebar"] .stButton button > div {{ justify-content: flex-start; width: 100%; }}
section[data-testid="stSidebar"] .stButton button p {{ text-align: left; color: #cbd5e1; }}
section[data-testid="stSidebar"] .stButton button:hover {{ background: #13233a; }}
section[data-testid="stSidebar"] .stButton button[kind="primary"] {{ background: #0e2a3d;
        box-shadow: inset 3px 0 0 var(--teal); }}
section[data-testid="stSidebar"] .stButton button[kind="primary"] p {{ color: #ffffff; font-weight: 600; }}
section[data-testid="stSidebar"] .stButton button:focus-visible {{ outline: 2px solid var(--teal); }}
section[data-testid="stSidebar"] [class*="st-key-nav_"] {{ margin-bottom: -12px; }}
.brand {{ padding: 4px 2px 8px; }}
.brand .name {{ font-size: 1.12rem; font-weight: 700; color: #ffffff !important; letter-spacing: -0.01em; }}
.brand .sub {{ font-size: 0.8rem; color: #67e8f9 !important; margin-top: 2px; }}
.brand .inst {{ font-size: 0.72rem; color: #8fa3bd !important; margin-top: 6px; }}

.pagehead {{ display: flex; justify-content: space-between; align-items: flex-end; gap: var(--s2);
        margin: 0 0 var(--s2) 0; }}
.pagehead h2 {{ margin: 0 !important; }}
.pagehead .crumb {{ font-size: 0.8rem; color: var(--muted); margin-bottom: 4px; }}
.badge {{ display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px;
        font-size: 0.75rem; font-weight: 600; border: 1px solid var(--rule); background: var(--surface); color: var(--ink); }}
.badge i {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; }}

.masthead {{ display: grid; grid-template-columns: minmax(280px, 1fr) 1.5fr; gap: var(--s3); align-items: center;
        background: var(--surface); border: 1px solid var(--rule); border-radius: 12px; padding: var(--s3);
        margin-bottom: var(--s3); }}
.masthead h1 {{ font-size: 1.9rem; line-height: 1.1; margin: 0; padding: 0; font-weight: 700; letter-spacing: -0.02em; }}
.masthead .tag {{ color: var(--teal); font-weight: 600; font-size: 0.95rem; margin-top: 6px; }}
.masthead .lede {{ color: var(--muted); font-size: 0.95rem; line-height: 1.55; margin: var(--s1) 0 0 0; max-width: 52ch; }}
.masthead svg {{ width: 100%; height: auto; display: block; }}
.masthead figcaption {{ font-size: 0.75rem; color: var(--muted); margin-top: 4px; }}
@media (max-width: 900px) {{ .masthead {{ grid-template-columns: 1fr; }} }}

.page-intro {{ color: #334155; font-size: 0.97rem; line-height: 1.6; max-width: 80ch; margin: 0 0 var(--s2) 0; }}
.card {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px; padding: var(--s2);
        height: 100%; }}
.card .label {{ color: var(--muted); font-size: 0.8rem; font-weight: 500; line-height: 1.3; display: flex;
        align-items: center; gap: 8px; }}
.card .label::before {{ content: ""; width: 8px; height: 8px; border-radius: 2px; background: var(--accent); }}
.card .value {{ color: var(--ink); font-size: 1.65rem; font-weight: 700; line-height: 1.2; margin-top: 6px;
        letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }}
.card .hint {{ color: #7b8aa0; font-size: 0.76rem; margin-top: 4px; line-height: 1.4; }}
.pill {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 600;
        margin: 2px 4px 2px 0; color: white; }}
.scope {{ display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 0.7rem; font-weight: 600;
        color: white; margin-top: 8px; margin-right: 4px; }}
div[data-testid="stExpander"] details {{ border: 1px solid var(--rule); border-radius: 10px; background: var(--surface); }}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{ background: var(--teal); }}
div[data-testid="stTabs"] button[aria-selected="true"] p {{ color: var(--ink); font-weight: 600; }}
div[data-testid="stPlotlyChart"] {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 10px;
        padding: var(--s1); }}
div[data-testid="stDataFrame"] {{ border: 1px solid var(--rule); border-radius: 10px; }}
.ctxbar {{ background: var(--surface); color: var(--ink); border: 1px solid var(--rule); border-radius: 10px;
        padding: 6px 12px; margin: 0 0 var(--s2) 0; font-size: 0.82rem; }}
.ctxchip {{ display: inline-block; background: #f1f5f9; border-radius: 6px; padding: 1px 8px; margin: 2px 3px; }}
.ctxchip b {{ color: var(--teal); font-weight: 600; margin-right: 4px; }}
table.facts {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; background: var(--surface); }}
table.facts th {{ text-align: left; color: var(--muted); font-weight: 600; border-bottom: 1px solid var(--rule); padding: 6px; }}
table.facts td {{ border-bottom: 1px solid #f1f5f9; padding: 6px; vertical-align: top; color: var(--ink); }}
table.facts td.src {{ color: var(--muted); font-size: 0.8rem; }}
.insight {{ background: #ecfeff; border: 1px solid #a5f3fc; border-radius: 10px; padding: 12px 16px;
        font-size: 0.92rem; color: var(--ink); margin: 4px 0 var(--s2) 0; max-width: 100ch; }}
</style>
"""
PRESENTATION_CSS = """
<style>
.block-container { max-width: 1600px; }
.stApp h2 { font-size: 2.1rem; }
.card .value { font-size: 2rem; }
</style>
"""


def apply_page_style(presentation: bool = False) -> None:
    st.markdown(CSS + (PRESENTATION_CSS if presentation else ""), unsafe_allow_html=True)
    apply_chart_scale(presentation)


def hero(title: str, subtitle: str) -> None:
    st.markdown(f'<div class="masthead" style="grid-template-columns:1fr"><div><h1>{title}</h1>'
                f'<p class="lede">{subtitle}</p></div></div>', unsafe_allow_html=True)  # fmt: skip


def _spectrum_svg(x, y, peaks, w=760, h=180) -> str:
    """Inline SVG of one spectrum, wavenumber axis high -> low (FTIR convention), peaks marked."""
    import numpy as np

    x, y = np.asarray(x, float), np.asarray(y, float)
    lo, hi = float(x.min()), float(x.max())
    pad_t, pad_b = 26, 34
    X = lambda v: (hi - v) / (hi - lo) * w  # noqa: E731
    Y = lambda v: pad_t + (1 - v) * (h - pad_t - pad_b)  # noqa: E731
    pts = " ".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in zip(x, y, strict=True))
    area = f"0,{h - pad_b} {pts} {w},{h - pad_b}"
    fam = SANS.replace("'", "")
    ticks = "".join(
        f'<line x1="{X(t):.1f}" x2="{X(t):.1f}" y1="{h - pad_b}" y2="{h - pad_b + 4}" stroke="#cbd5e1"/>'
        f'<text x="{X(t):.1f}" y="{h - pad_b + 16}" font-size="10" fill="{MUTED}" text-anchor="middle" '
        f'font-family="{fam}">{t}</text>'
        for t in range(int(np.ceil(lo / 500) * 500), int(hi) + 1, 500)
    )
    marks = "".join(
        f'<line x1="{X(px):.1f}" x2="{X(px):.1f}" y1="{Y(py) - 4:.1f}" y2="{Y(py) - 12:.1f}" stroke="{INK}"/>'
        f'<text x="{X(px):.1f}" y="{Y(py) - 15:.1f}" font-size="10.5" font-weight="600" fill="{INK}" '
        f'text-anchor="middle" font-family="{fam}">{px:.0f}</text>'
        for px, py in peaks
    )
    return (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Representative infrared spectrum">'
            f'<defs><linearGradient id="sg" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="{TEAL}" '
            f'stop-opacity="0.18"/><stop offset="1" stop-color="{TEAL}" stop-opacity="0"/></linearGradient></defs>'
            f'<polygon points="{area}" fill="url(#sg)"/>'
            f'<line x1="0" x2="{w}" y1="{h - pad_b}" y2="{h - pad_b}" stroke="#cbd5e1"/>{ticks}'
            f'<polyline points="{pts}" fill="none" stroke="{TEAL}" stroke-width="1.8" stroke-linejoin="round"/>{marks}'
            f'<text x="{w / 2}" y="{h - 2}" font-size="10" fill="{MUTED}" text-anchor="middle" font-family="{fam}">'
            f"Wavenumber (cm⁻¹)</text></svg>")  # fmt: skip


def masthead(title: str, tagline: str, lede: str, spectrum: dict | None) -> None:
    fig = ""
    if spectrum:
        fig = (f"<figure style='margin:0'>{_spectrum_svg(spectrum['x'], spectrum['y'], spectrum['peaks'])}"
               f"<figcaption>{spectrum['caption']}</figcaption></figure>")  # fmt: skip
    st.markdown(f'<div class="masthead"{"" if fig else " style=grid-template-columns:1fr"}><div><h1>{title}</h1>'
                f'<div class="tag">{tagline}</div><p class="lede">{lede}</p></div>{fig}</div>',
                unsafe_allow_html=True)  # fmt: skip


def badge(text: str, colour: str = TEAL) -> str:
    return f'<span class="badge"><i style="background:{colour}"></i>{text}</span>'


def page_header(title: str, group: str = "", badges: list[str] | None = None) -> None:
    from .ui import present

    right = "".join(badges or [])
    crumb = f'<div class="crumb">{group}</div>' if group else ""
    st.markdown(f'<div class="pagehead"><div>{crumb}<h2>{present(title)}</h2></div><div>{right}</div></div>',
                unsafe_allow_html=True)  # fmt: skip


def intro(text: str) -> None:
    """Short page description. Hidden in Presentation mode (no instructional paragraphs there)."""
    from .ui import is_presentation, present

    if not is_presentation():
        st.markdown(f'<div class="page-intro">{present(text)}</div>', unsafe_allow_html=True)


def cards(items: list[tuple], per_row: int = 4) -> None:
    """items: (label, value, hint, accent_colour)."""
    from .ui import present

    for start in range(0, len(items), per_row):
        cols = st.columns(per_row)
        for col, item in zip(cols, items[start : start + per_row], strict=False):
            label, value = re.sub(r"^[^\w(<]+\s*", "", str(item[0])), item[1]
            hint = item[2] if len(item) > 2 else ""
            accent = item[3] if len(item) > 3 else PALETTE[(start + cols.index(col)) % len(PALETTE)]
            col.markdown(f'<div class="card" style="--accent:{accent}"><div class="label">{present(label)}</div>'
                         f'<div class="value">{value}</div><div class="hint">{present(hint)}</div></div>',
                         unsafe_allow_html=True)  # fmt: skip
        st.write("")


def pill(text: str, colour: str) -> str:
    from .ui import present

    return f'<span class="pill" style="background:{colour}">{present(text)}</span>'
