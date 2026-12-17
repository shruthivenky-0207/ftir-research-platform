"""Gold processing configuration: canonical, versioned, hashable.

config_id = sha256(canonical JSON of all parameters + GOLD_VERSION)[:16]. Identical parameters
always give the same id (key order, float formatting and defaults are normalized), so re-running
an identical configuration on the same Silver snapshot maps to the same logical outputs.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

GOLD_VERSION = "ftir_platform.gold/1.0.0"
EXCLUDED_SAMPLE_PREFIXES = ("261005_",)  # cube-only: no per-tile reference -> no valid absorbance


@dataclass(frozen=True)
class QCConfig:
    high_ab_threshold: float = 2.5
    broadband_frac: float = 0.5
    noisy_sat_factor: float = 5.0
    negative_ab_threshold: float = -0.1
    min_snr: float = 10.0
    co2_threshold: float = 0.05
    water_factor: float = 3.0
    water_flag: bool = (
        False  # metric only: no reliable rule without a vapour reference (Phase 4 finding)
    )
    min_coverage_cm1: float = 2000.0


@dataclass(frozen=True)
class BaselineConfig:
    method: str = "asls"  # "none" | "asls" | "rubberband"
    lam: float = 1e6  # AsLS smoothness (lambda)
    p: float = 0.001  # AsLS asymmetry
    n_iter: int = 10


@dataclass(frozen=True)
class SmoothingConfig:
    method: str = "none"  # "none" | "savgol"
    window: int = 7  # points (must be odd, > polyorder)
    polyorder: int = 2


@dataclass(frozen=True)
class NormalizationConfig:
    method: str = "none"  # "none" | "l2" | "snv"


@dataclass(frozen=True)
class GoldConfig:
    name: str
    qc: QCConfig = field(default_factory=QCConfig)
    baseline: BaselineConfig = field(default_factory=BaselineConfig)
    smoothing: SmoothingConfig = field(default_factory=SmoothingConfig)
    normalization: NormalizationConfig = field(default_factory=NormalizationConfig)
    grid: str = "native"  # native Silver grid (single grid verified); see grid_alignment

    def canonical(self) -> str:
        d = asdict(self)
        d.pop("name")  # the label does not change the science
        d["gold_version"] = GOLD_VERSION
        return json.dumps(d, sort_keys=True, separators=(",", ":"), default=_canon)

    @property
    def config_id(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()[:16]

    def validate(self) -> None:
        from .preprocessing import validate_smoothing

        if self.baseline.method not in ("none", "asls", "rubberband"):
            raise ValueError(f"unknown baseline method {self.baseline.method}")
        if self.normalization.method not in ("none", "l2", "snv"):
            raise ValueError(f"unknown normalization {self.normalization.method}")
        if self.baseline.method == "asls" and not (
            0 < self.baseline.p < 0.5 and self.baseline.lam > 0
        ):
            raise ValueError("AsLS requires 0 < p < 0.5 and lam > 0")
        if self.smoothing.method == "savgol":
            validate_smoothing(self.smoothing.window, self.smoothing.polyorder, n_points=882)
        elif self.smoothing.method != "none":
            raise ValueError(f"unknown smoothing {self.smoothing.method}")


def _canon(o):
    if isinstance(o, float):
        return repr(o)
    raise TypeError(type(o))


# Benchmark variants required by Phase 4 (A-D) + rubber-band alternative for B/C
VARIANTS = {
    "A_control": GoldConfig("A_control", baseline=BaselineConfig("none")),
    "B_asls": GoldConfig("B_asls", baseline=BaselineConfig("asls")),
    "B_rubberband": GoldConfig("B_rubberband", baseline=BaselineConfig("rubberband")),
    "C_asls_l2": GoldConfig("C_asls_l2", baseline=BaselineConfig("asls"),
                            normalization=NormalizationConfig("l2")),
    "C_asls_snv": GoldConfig("C_asls_snv", baseline=BaselineConfig("asls"),
                             normalization=NormalizationConfig("snv")),
    "D_asls_sg_l2": GoldConfig("D_asls_sg_l2", baseline=BaselineConfig("asls"),
                               smoothing=SmoothingConfig("savgol", 7, 2),
                               normalization=NormalizationConfig("l2")),
}  # fmt: skip
