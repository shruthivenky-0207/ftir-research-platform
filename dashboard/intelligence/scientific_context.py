"""AnalysisContext: the single description of 'what the researcher is looking at right now'.

The sidebar and pages write it; charts, metric cards, exports and the Research Copilot read it. It holds only
identifiers and settings (never spectral arrays), so it is cheap to copy and safe to show.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace

from ftir_platform.gold.configuration import QCConfig


@dataclass(frozen=True)
class SpectrumRef:
    tile_id: str  # source_sha256 of the OPUS file, or "upload:<sha>" for an uploaded set
    pixel_row: int | None
    pixel_col: int | None
    index: int | None = None  # row index inside an uploaded set without coordinates

    @property
    def label(self) -> str:
        if self.pixel_row is not None:
            return f"Row {self.pixel_row} · Column {self.pixel_col}"
        return f"spectrum {self.index}"


@dataclass(frozen=True)
class AnalysisContext:
    dataset: str = "pilot"  # "pilot" (local Silver slice) | "upload"
    sample_key: str | None = None  # registry key (sample id, or folder if ambiguous)
    tile_id: str | None = None
    channel: str = "absorbance"
    pixel_row: int | None = None
    pixel_col: int | None = None
    wn_range: tuple[float, float] | None = None  # (low, high) cm^-1 of interest
    high_ab: float = 2.5
    negative_ab: float = -0.1
    broadband_frac: float = 0.5
    data_stage: str = "Silver (raw instrument measurement)"
    processing: dict = field(
        default_factory=lambda: {
            "baseline": "AsLS",
            "lam": 1e6,
            "p": 0.001,
            "normalization": "L2",
            "smoothing": "none",
            "window": 7,
            "polyorder": 2,
        }  # fmt: skip
    )
    comparison: tuple[SpectrumRef, ...] = ()
    roi: tuple[int, int, int, int] | None = (
        None  # (row0, row1, col0, col1), inclusive, recorded coordinates
    )
    neighbourhood: int = 3
    anomaly_method: str = "robust"
    anomaly_threshold: float = 3.5
    anomaly_k: int = 5

    def with_(self, **kw) -> AnalysisContext:
        return replace(self, **kw)

    @property
    def qc_config(self) -> QCConfig:
        return QCConfig(high_ab_threshold=self.high_ab, negative_ab_threshold=self.negative_ab,
                        broadband_frac=self.broadband_frac)  # fmt: skip

    @property
    def pixel(self) -> SpectrumRef | None:
        if self.tile_id is None or self.pixel_row is None or self.pixel_col is None:
            return None
        return SpectrumRef(self.tile_id, int(self.pixel_row), int(self.pixel_col))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["comparison"] = [asdict(c) for c in self.comparison]
        return d

    def summary(self) -> list[tuple[str, str]]:
        """Human-readable chips for the 'active context' bar."""
        out = [("Data", "Local Silver slice" if self.dataset == "pilot" else "Uploaded file")]
        if self.sample_key:
            out.append(("Sample", self.sample_key))
        if self.tile_id:
            out.append(("Tile", self.tile_id[:12] + "…"))
        if self.pixel_row is not None:
            out.append(("Pixel", f"Row {self.pixel_row} · Column {self.pixel_col}"))
        out.append(("Channel", self.channel))
        if self.wn_range:
            out.append(("Window", f"{self.wn_range[0]:,.0f}–{self.wn_range[1]:,.0f} cm⁻¹"))
        out.append(("QC limit", f"absorbance > {self.high_ab:g}"))
        if self.roi:
            out.append(
                ("ROI", f"rows {self.roi[0]}–{self.roi[1]} × cols {self.roi[2]}–{self.roi[3]}")
            )
        if self.comparison:
            out.append(("Comparing", f"{len(self.comparison)} spectra"))
        return out
