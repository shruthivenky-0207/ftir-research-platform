"""Plotly figure builders (pure functions; no Streamlit, no network). Values are always plotted as given."""

from __future__ import annotations

import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from .theme import PALETTE, SEQUENTIAL, STATUS_COLORS, WAVENUMBER_AXIS

WN_TITLE = WAVENUMBER_AXIS


def _hex_to_rgba(h: str, a: float) -> str:
    h = h.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


def _wn_axis(fig, **kw):
    fig.update_xaxes(title=WN_TITLE, autorange="reversed", **kw)  # FTIR convention: high -> low


# ----------------------------------------------------------------------------- spectra
def spectrum_figure(
    axis, series, y_label: str, title: str = "", height: int = 470, fill: bool = False
) -> go.Figure:
    """series: list of (label, y) or (label, y, style). Wavenumber decreases left -> right."""
    fig = go.Figure()
    for i, item in enumerate(series):
        label, y = item[0], item[1]
        style = item[2] if len(item) > 2 else {}
        colour = style.get("color", PALETTE[i % len(PALETTE)])
        fig.add_trace(go.Scatter(
            x=np.asarray(axis), y=np.asarray(y, dtype=float), mode="lines", name=label,
            line=dict(width=style.get("width", 2.0), color=colour, dash=style.get("dash")),
            fill="tozeroy" if (fill and i == 0) else None, fillcolor=_hex_to_rgba(colour, 0.12) if fill else None,
            hovertemplate="%{x:.1f} cm⁻¹<br>%{y:.4f}<extra>" + label + "</extra>"))  # fmt: skip
    fig.update_layout(title=title, height=height, hovermode="x unified",
                      legend=dict(orientation="h", y=-0.22, x=0))  # fmt: skip
    _wn_axis(fig)
    fig.update_yaxes(title=y_label)
    return fig


def add_regions(fig: go.Figure, regions: dict[str, tuple[float, float, str]]) -> go.Figure:
    """regions: name -> (low, high, colour). Shaded bands with plain-language captions."""
    for name, (lo, hi, colour) in regions.items():
        fig.add_vrect(x0=lo, x1=hi, fillcolor=colour, opacity=0.13, line_width=0,
                      annotation_text=name, annotation_position="top left", annotation_font_size=11,
                      annotation_font_color=colour)  # fmt: skip
    return fig


def spread_band_figure(axis, spectra, y_label: str, title: str, highlight=None) -> go.Figure:
    """Typical spectrum of a tile: median line with 25–75% and 5–95% bands across all pixels."""
    Y = np.asarray(spectra, dtype=float)
    with np.errstate(all="ignore"):
        p5, p25, p50, p75, p95 = (np.nanpercentile(Y, q, axis=0) for q in (5, 25, 50, 75, 95))
    x = np.asarray(axis)
    fig = go.Figure()
    for lo, hi, colour, name in (
        (p5, p95, PALETTE[4], "Middle 90% of pixels"),
        (p25, p75, PALETTE[0], "Middle 50% of pixels"),
    ):
        fig.add_trace(go.Scatter(x=x, y=hi, line=dict(width=0), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=x, y=lo, fill="tonexty", fillcolor=_hex_to_rgba(colour, 0.22), line=dict(width=0),
                                 name=name, hoverinfo="skip"))  # fmt: skip
    fig.add_trace(go.Scatter(x=x, y=p50, line=dict(color="#142a30", width=2.4), name="Typical pixel (median)",
                             hovertemplate="%{x:.1f} cm⁻¹<br>median %{y:.4f}<extra></extra>"))  # fmt: skip
    if highlight is not None:
        label, y = highlight
        fig.add_trace(
            go.Scatter(
                x=x,
                y=np.asarray(y, float),
                line=dict(color=PALETTE[1], width=2, dash="dot"),
                name=label,
            )
        )
    fig.update_layout(
        title=title, height=460, hovermode="x unified", legend=dict(orientation="h", y=-0.22)
    )
    _wn_axis(fig)
    fig.update_yaxes(title=y_label)
    return fig


def density_map_figure(axis, spectra, y_label: str, title: str, bins: int = 120) -> go.Figure:
    """Where the measured values concentrate at each wavenumber (2-D histogram of all pixels)."""
    Y = np.asarray(spectra, dtype=float)
    x = np.repeat(np.asarray(axis)[None, :], Y.shape[0], axis=0).ravel()
    y = Y.ravel()
    ok = np.isfinite(y)
    lo, hi = np.nanpercentile(y[ok], [0.5, 99.5]) if ok.any() else (0, 1)
    fig = go.Figure(go.Histogram2d(x=x[ok], y=y[ok], nbinsx=min(220, Y.shape[1]), nbinsy=bins, ybins=dict(start=lo, end=hi),
                                   colorscale=SEQUENTIAL, zsmooth="best", colorbar=dict(title="number of<br>pixels"),
                                   hovertemplate="%{x:.0f} cm⁻¹<br>value %{y:.3f}<br>%{z} pixels<extra></extra>"))  # fmt: skip
    fig.update_layout(title=title, height=460)
    _wn_axis(fig)
    fig.update_yaxes(title=y_label)
    return fig


def ridgeline_figure(axis, series, title: str, y_label: str) -> go.Figure:
    """Stacked, offset spectra (a 'ridgeline') so several pixels can be compared without overlap."""
    fig = go.Figure()
    offset = 0.0
    spans = [
        np.nanmax(np.asarray(y, float)) - np.nanmin(np.asarray(y, float)) for _, y, *_ in series
    ]
    step = 0.8 * (np.nanmedian(spans) if spans else 1.0) or 1.0
    for i, (label, y, *_) in enumerate(series):
        y = np.asarray(y, float)
        base = offset - np.nanmin(y)
        colour = PALETTE[i % len(PALETTE)]
        fig.add_trace(
            go.Scatter(
                x=axis,
                y=np.full_like(y, offset),
                line=dict(width=0),
                showlegend=False,
                hoverinfo="skip",
            )
        )
        fig.add_trace(go.Scatter(x=axis, y=y + base, fill="tonexty", fillcolor=_hex_to_rgba(colour, 0.25),
                                 line=dict(color=colour, width=1.8), name=label,
                                 customdata=y, hovertemplate="%{x:.1f} cm⁻¹<br>measured %{customdata:.4f}<extra>" + label + "</extra>"))  # fmt: skip
        offset += step
    fig.update_layout(
        title=title,
        height=max(380, 90 * len(series) + 160),
        hovermode="closest",
        legend=dict(orientation="h", y=-0.18),
    )
    _wn_axis(fig)
    fig.update_yaxes(title=f"{y_label} (curves stacked for readability)", showticklabels=False)
    return fig


# ----------------------------------------------------------------------------- spatial
def heatmap_figure(
    grid: np.ndarray,
    title: str,
    colorbar: str,
    highlight=None,
    height: int = 540,
    clickable: bool = False,
    roi=None,
    box_select: bool = False,
) -> go.Figure:
    """grid[row, col] in recorded pixel coordinates; row 0 drawn at the TOP. NaN = missing pixel."""
    rows, cols = grid.shape
    fig = go.Figure(go.Heatmap(z=grid, x=list(range(cols)), y=list(range(rows)), colorscale=SEQUENTIAL,
                               colorbar=dict(title=colorbar), hoverongaps=False, xgap=1, ygap=1,
                               hovertemplate="Row %{y} · Column %{x}<br>%{z:.4f}<extra></extra>"))  # fmt: skip
    if clickable:  # transparent point per pixel so a click selects it (Streamlit point selection)
        rr, cc = np.mgrid[0:rows, 0:cols]
        fig.add_trace(go.Scatter(x=cc.ravel(), y=rr.ravel(), mode="markers", customdata=grid.ravel(), showlegend=False,
                                 marker=dict(size=max(6, int(height / rows * 0.6)), symbol="square", color="rgba(0,0,0,0)"),
                                 selected=dict(marker=dict(color="rgba(0,0,0,0)")), unselected=dict(marker=dict(opacity=1)),
                                 hovertemplate="Row %{y} · Column %{x}<br>%{customdata:.4f}<br><i>click to select</i><extra></extra>"))  # fmt: skip
        fig.data[0].hoverinfo = "skip"
        fig.data[0].hovertemplate = None
        fig.update_layout(clickmode="event+select", dragmode="select" if box_select else False)
    if roi is not None:  # (r0, r1, c0, c1) inclusive
        fig.add_shape(type="rect", x0=roi[2] - 0.5, x1=roi[3] + 0.5, y0=roi[0] - 0.5, y1=roi[1] + 0.5,
                      line=dict(color="#facc15", width=3, dash="dash"))  # fmt: skip
    if highlight is not None:
        r, c = highlight
        fig.add_shape(
            type="rect",
            x0=c - 0.5,
            x1=c + 0.5,
            y0=r - 0.5,
            y1=r + 0.5,
            line=dict(color="#ffffff", width=4),
        )
    fig.update_layout(title=title, height=height, plot_bgcolor="#142a30")
    fig.update_yaxes(
        title="Row (as recorded by the camera)",
        autorange="reversed",
        scaleanchor="x",
        constrain="domain",
        showgrid=False,
    )
    fig.update_xaxes(title="Column (as recorded by the camera)", constrain="domain", showgrid=False)
    return fig


def surface_figure(grid: np.ndarray, title: str, z_label: str) -> go.Figure:
    """The same pixel map as a rotatable 3-D landscape."""
    rows, cols = grid.shape
    fig = go.Figure(go.Surface(z=grid, x=list(range(cols)), y=list(range(rows)), colorscale=SEQUENTIAL,
                               colorbar=dict(title=z_label), contours=dict(z=dict(show=True, usecolormap=True, project_z=True)),
                               hovertemplate="Row %{y} · Column %{x}<br>%{z:.4f}<extra></extra>"))  # fmt: skip
    fig.update_layout(title=title, height=560, scene=dict(xaxis_title="Column", yaxis_title="Row", zaxis_title=z_label,
                                                          yaxis=dict(autorange="reversed"), camera=dict(eye=dict(x=1.5, y=-1.5, z=0.9))),
                      margin=dict(l=0, r=0, t=60, b=0))  # fmt: skip
    return fig


def row_waterfall_figure(
    axis, spectra_by_col: list[tuple[int, np.ndarray]], title: str, y_label: str
) -> go.Figure:
    """3-D 'waterfall' of every spectrum along one detector row."""
    fig = go.Figure()
    n = len(spectra_by_col)
    for k, (col, y) in enumerate(spectra_by_col):
        colour = (
            PALETTE[k % len(PALETTE)]
            if n <= 12
            else f"hsl({int(260 - 220 * k / max(n - 1, 1))},75%,50%)"
        )
        fig.add_trace(go.Scatter3d(x=np.asarray(axis), y=np.full(len(axis), col), z=np.asarray(y, float), mode="lines",
                                   line=dict(color=colour, width=3), name=f"Column {col}", showlegend=False,
                                   hovertemplate="%{x:.0f} cm⁻¹ · Column %{y}<br>%{z:.4f}<extra></extra>"))  # fmt: skip
    fig.update_layout(title=title, height=560, margin=dict(l=0, r=0, t=60, b=0),
                      scene=dict(xaxis=dict(title="Wavenumber (cm⁻¹)", autorange="reversed"), yaxis_title="Column",
                                 zaxis_title=y_label, camera=dict(eye=dict(x=1.6, y=-1.4, z=0.8))))  # fmt: skip
    return fig


def grid_from(meta, values, rows: int = 32, cols: int = 32) -> np.ndarray:
    """Place values on the recorded pixel grid using pixel_row / pixel_col (never record order)."""
    g = np.full((rows, cols), np.nan)
    r = meta["pixel_row"].to_numpy(int)
    c = meta["pixel_col"].to_numpy(int)
    ok = (r >= 0) & (r < rows) & (c >= 0) & (c < cols)
    g[r[ok], c[ok]] = np.asarray(values, dtype=float)[ok]
    return g


# ----------------------------------------------------------------------------- distributions / quality
def histogram_figure(values, title: str, x_label: str, thresholds=None, log_y: bool = False, height: int = 380,
                     zones=None) -> go.Figure:  # fmt: skip
    """zones: list of (low, high, colour, name) painted behind the bars."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    fig = go.Figure(go.Histogram(x=v, nbinsx=90, marker=dict(color=PALETTE[0], line=dict(width=0)), opacity=0.9,
                                 hovertemplate="%{x}<br>%{y:,} spectra<extra></extra>"))  # fmt: skip
    for lo, hi, colour, name in zones or []:
        fig.add_vrect(x0=lo, x1=hi, fillcolor=colour, opacity=0.12, line_width=0, annotation_text=name,
                      annotation_position="top left", annotation_font_color=colour)  # fmt: skip
    for t, label in thresholds or []:
        fig.add_vline(x=t, line=dict(color=PALETTE[1], dash="dash", width=2), annotation_text=label)
    fig.update_layout(title=title, height=height, bargap=0.04)
    fig.update_xaxes(title=x_label)
    fig.update_yaxes(title="Number of spectra", type="log" if log_y else "linear")
    return fig


def donut_figure(counts: dict[str, int], title: str, centre: str = "") -> go.Figure:
    labels = list(counts)
    colours = [STATUS_COLORS.get(k, PALETTE[i % len(PALETTE)]) for i, k in enumerate(labels)]
    fig = go.Figure(go.Pie(labels=labels, values=list(counts.values()), hole=0.62, marker=dict(colors=colours,
                           line=dict(color="white", width=3)), sort=False, textinfo="percent",
                           hovertemplate="%{label}<br>%{value:,} spectra (%{percent})<extra></extra>"))  # fmt: skip
    fig.update_layout(title=title, height=380, showlegend=True, legend=dict(orientation="v", x=1.02, y=0.5),
                      annotations=[dict(text=centre, showarrow=False, font=dict(size=16, color="#142a30"))])  # fmt: skip
    return fig


def gauge_figure(value_pct: float, title: str, colour: str = "#4f7a28") -> go.Figure:
    fig = go.Figure(go.Indicator(mode="gauge+number", value=value_pct, number=dict(suffix="%", font=dict(size=34)),
                                 gauge=dict(axis=dict(range=[0, 100]), bar=dict(color=colour),
                                            steps=[dict(range=[0, 60], color="#fee2e2"), dict(range=[60, 85], color="#fef3c7"),
                                                   dict(range=[85, 100], color="#dcfce7")]),
                                 title=dict(text=title, font=dict(size=15))))  # fmt: skip
    fig.update_layout(height=260, margin=dict(l=20, r=20, t=60, b=10))
    return fig


def sankey_figure(
    nodes: list[str],
    links: list[tuple[int, int, float]],
    title: str,
    node_colours=None,
    height: int = 430,
) -> go.Figure:
    cols = node_colours or [PALETTE[i % len(PALETTE)] for i in range(len(nodes))]
    fig = go.Figure(go.Sankey(
        node=dict(label=nodes, color=cols, pad=22, thickness=22, line=dict(color="white", width=1)),
        link=dict(source=[a for a, _, _ in links], target=[b for _, b, _ in links], value=[v for *_, v in links],
                  color=[_hex_to_rgba(cols[b], 0.35) for _, b, _ in links])))  # fmt: skip
    fig.update_layout(title=title, height=height, font=dict(size=13))
    return fig


def treemap_figure(counts: dict[str, int], title: str) -> go.Figure:
    labels = list(counts)
    fig = go.Figure(go.Treemap(labels=labels, parents=[""] * len(labels), values=list(counts.values()),
                               marker=dict(colors=[PALETTE[i % len(PALETTE)] for i in range(len(labels))]),
                               texttemplate="<b>%{label}</b><br>%{value:,} spectra",
                               hovertemplate="%{label}<br>%{value:,} spectra<extra></extra>"))  # fmt: skip
    fig.update_layout(title=title, height=420, margin=dict(l=10, r=10, t=60, b=10))
    return fig


def sunburst_figure(ids, labels, parents, values, title: str) -> go.Figure:
    fig = go.Figure(go.Sunburst(ids=ids, labels=labels, parents=parents, values=values, branchvalues="total",
                                insidetextorientation="radial", marker=dict(colorscale=SEQUENTIAL),
                                hovertemplate="%{label}<br>%{value:,} spectra<extra></extra>"))  # fmt: skip
    fig.update_layout(title=title, height=520, margin=dict(l=10, r=10, t=60, b=10))
    return fig


def violin_figure(
    groups: dict[str, np.ndarray], title: str, y_label: str, threshold=None
) -> go.Figure:
    fig = go.Figure()
    for i, (name, vals) in enumerate(groups.items()):
        v = np.asarray(vals, float)
        v = v[np.isfinite(v)]
        fig.add_trace(go.Violin(y=v, name=name, box_visible=True, meanline_visible=True, line_color=PALETTE[i % len(PALETTE)],
                                fillcolor=_hex_to_rgba(PALETTE[i % len(PALETTE)], 0.35), points=False, spanmode="hard"))  # fmt: skip
    if threshold is not None:
        fig.add_hline(
            y=threshold[0], line=dict(color=PALETTE[1], dash="dash"), annotation_text=threshold[1]
        )
    fig.update_layout(title=title, height=440, showlegend=False)
    fig.update_yaxes(title=y_label)
    return fig


# ----------------------------------------------------------------------------- preprocessing
def preprocessing_panels(axis, measured, baseline, corrected, processed, peaks: dict, y_label: str,
                         processed_label: str) -> go.Figure:  # fmt: skip
    """Three linked panels: measured + estimated baseline, after baseline removal, final processed result.
    peaks: {'kept': idx, 'lost': idx, 'new': idx} indices into the axis (markers on the relevant panels)."""
    x = np.asarray(axis)
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.07,
                        subplot_titles=("1 · Measured spectrum and the estimated background (baseline)",
                                        "2 · After removing the background", "3 · " + processed_label))  # fmt: skip
    fig.add_trace(
        go.Scatter(
            x=x,
            y=baseline,
            line=dict(color=PALETTE[3], width=2, dash="dash"),
            name="Estimated background",
        ),
        1,
        1,
    )
    fig.add_trace(go.Scatter(x=x, y=measured, fill="tonexty", fillcolor=_hex_to_rgba(PALETTE[3], 0.18),
                             line=dict(color="#142a30", width=2), name="Measured"), 1, 1)  # fmt: skip
    fig.add_trace(go.Scatter(x=x, y=corrected, fill="tozeroy", fillcolor=_hex_to_rgba(PALETTE[2], 0.2),
                             line=dict(color=PALETTE[2], width=2), name="Background removed"), 2, 1)  # fmt: skip
    fig.add_trace(
        go.Scatter(x=x, y=processed, line=dict(color=PALETTE[4], width=2), name="Final processed"),
        3,
        1,
    )
    for key, colour, symbol, name, row, y in (("kept", "#4f7a28", "triangle-down", "Peak kept", 1, measured),
                                              ("lost", "#b42318", "x", "Peak lost after processing", 1, measured),
                                              ("new", "#c98a1b", "star", "New peak after processing", 3, processed)):  # fmt: skip
        idx = np.asarray(peaks.get(key, []), int)
        if idx.size:
            fig.add_trace(go.Scatter(x=x[idx], y=np.asarray(y, float)[idx], mode="markers", name=name,
                                     marker=dict(color=colour, size=11, symbol=symbol, line=dict(color="white", width=1))), row, 1)  # fmt: skip
    fig.update_layout(height=820, hovermode="x unified", legend=dict(orientation="h", y=-0.08))
    fig.update_xaxes(autorange="reversed")
    fig.update_xaxes(title=WN_TITLE, row=3, col=1)
    fig.update_yaxes(title=y_label, row=1, col=1)
    fig.update_yaxes(title=y_label, row=2, col=1)
    fig.update_yaxes(title="unitless", row=3, col=1)
    return fig


def stage_bars_figure(stages: list[tuple[str, int, str]], title: str) -> go.Figure:
    """Horizontal bars on a logarithmic scale so very different counts stay visible; exact counts as labels."""
    names = [s[0] for s in stages][::-1]
    vals = [s[1] for s in stages][::-1]
    cols = [s[2] for s in stages][::-1]
    fig = go.Figure(go.Bar(x=vals, y=names, orientation="h", marker=dict(color=cols, line=dict(color="white", width=2)),
                           text=[f"{v:,}" for v in vals], textposition="outside", cliponaxis=False,
                           hovertemplate="%{y}<br>%{x:,} spectra<extra></extra>"))  # fmt: skip
    fig.update_layout(
        title=title, height=110 + 70 * len(stages), margin=dict(l=20, r=90, t=60, b=50)
    )
    fig.update_xaxes(
        type="log", title="Number of spectra (each step on this scale is ten times larger)"
    )
    return fig
