"""Phase 5 matching/decision configuration: canonical, versioned, hashable.

Thresholds are ENGINEERING placeholders. There's no calibration data, so they carry no
statistical meaning. Production values require lab approval plus independent validation.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

IDENT_VERSION = "ftir_platform.identification/0.1.0"
METHODS = ("pearson", "cosine", "sam")  # sam: spectral angle in radians, LOWER is better


@dataclass(frozen=True)
class MatchingConfig:
    methods: tuple[str, ...] = METHODS
    top_k: int = 5
    min_overlap_points: int = 200  # minimum shared, unmasked grid points
    mask_ranges: tuple[tuple[float, float], ...] = ()  # e.g. ((1199.0, 1250.0),) pending lab Q2
    require_same_mode: bool = True  # absorbance vs transmittance, measurement geometry
    # ---- decision policy (engineering placeholders; not calibrated)
    primary_method: str = "pearson"
    min_score: float | None = None  # None = no production threshold set -> UNKNOWN gate disabled
    min_margin: float | None = None  # material-level margin between top-2 materials
    require_method_agreement: bool = True
    allowed_qc_status: tuple[str, ...] = ("ELIGIBLE", "WARNING")
    name: str = field(default="default", compare=False)

    def canonical(self) -> str:
        d = asdict(self)
        d.pop("name")
        d["ident_version"] = IDENT_VERSION
        return json.dumps(d, sort_keys=True, separators=(",", ":"), default=list)

    @property
    def config_id(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()[:16]

    def validate(self) -> None:
        bad = set(self.methods) - set(METHODS)
        if bad or not self.methods:
            raise ValueError(f"unknown matching methods {bad or 'none'}")
        if self.primary_method not in self.methods:
            raise ValueError("primary_method must be one of methods")
        if self.top_k < 1:
            raise ValueError("top_k must be >= 1")
        for lo, hi in self.mask_ranges:
            if lo >= hi:
                raise ValueError(f"bad mask range {(lo, hi)}")
