"""Silver v2 processing configuration: canonical, versioned, hashable, with explicit lab-approval state.

config_id = sha256(canonical JSON of every parameter + SILVER_V2_VERSION + PARSER_VERSION)[:16].
The same parameters always give the same id, so lineage rows can be joined back to the exact
settings that produced them.

Nothing in this file is a lab-approved scientific decision. LAB_DECISIONS records, for every open
question, the value the code uses today and why. A value marked PENDING_LAB_APPROVAL is an
engineering default: Silver stores the measurement and the metric, never a scientific verdict.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

from ..gold.configuration import QCConfig
from ..opus import PARSER_VERSION
from . import SILVER_V2_VERSION

PENDING = "PENDING_LAB_APPROVAL"


@dataclass(frozen=True)
class BaselineDetectorConfig:
    """The dashboard's existing anomaly detector (dashboard/intelligence/anomaly.py), unchanged defaults."""

    methods: tuple[str, ...] = ("robust", "pca", "spatial")
    k: int = 5  # PCA components
    size: int = 3  # spatial window (odd)
    threshold: float = 3.5  # robust z of the score
    shape_only: bool = False


@dataclass(frozen=True)
class EnhancedQualityConfig:
    """Experimental explainable artifact rules. Thresholds are versioned here; none is lab-approved."""

    spike_z: float = 12.0  # neighbour-referenced 2nd-difference robust z for a 1-point spike
    spike_max_width: int = 2  # points; wider features are spectral bands, not spikes
    spike_min_cm1: float = 1300.0  # low-transmission edge (1200-1300) excluded from spike search
    broadband_frac: float = (
        0.9  # offset+slope energy share of an isolated deviation => gain artifact
    )
    band_structure_max: float = (
        3.0  # rms after offset+slope removal / background-pixel median; above => bands
    )
    flat_ptp: float = 1e-6  # AU peak-to-peak below which a spectrum is constant
    dead_sm_rel: float = 1e-3  # ScSm peak-to-peak / tile-median ScSm peak-to-peak: dead element
    saturation_ab: float = 2.5  # AU, same value as the (pending) high-absorbance threshold
    saturation_frac: float = (
        0.05  # share of points above saturation_ab to call a spectrum saturated
    )
    drift_z: float = 6.0  # robust z (within tile) of the end-to-end baseline offset
    isolation_z: float = 3.5  # robust z of the neighbour-referenced distance
    coherence_cos: float = 0.8  # cosine between a pixel's and its neighbours' deviation vectors
    coherence_min_neighbours: int = 2  # neighbours sharing the deviation => coherent region
    stripe_z: float = 6.0  # robust z of a row/column median quiet-region level
    stripe_min_frac: float = 0.75  # share of the row/column deviating in the same direction
    sample_outlier_z: float = 3.5  # tile-vs-sample robust z
    min_reference_tiles: int = 8  # fewer comparable tiles => INSUFFICIENT_REFERENCE


@dataclass(frozen=True)
class UpstreamSubtractionCompat:
    """Lab upstream particle background subtraction, as far as Bronze evidence establishes it.

    Evidence (Bronze, read 2026-11-21): */prediction_descriptions.yaml ('size-gated adaptive
    (inpainting <=55um, annular >55um)', 882-channel spectra), *_subtraction_summary.csv
    (per-object d_eq_um, size_category, method_used, co2_inpainted), */ftir_<n>.csv (corrected
    particle spectra on the OPUS axis, truncated at 1250 cm^-1). The generating code (and Gavin's
    dashboard repository) was NOT accessible, so `verified` is False for every operation.
    """

    setting_id: str = "upstream_size_gated_v3_evidence"
    size_gate_um: float = 55.0  # d_eq <= gate -> small
    small_method: str = "pca_inpaint"
    large_method: str = "flat_annular_mean"
    co2_inpainted: bool = True
    axis_low_cm1: float = 1250.0  # corrected spectra keep 866 of 882 points (>= 1250 cm^-1)
    # UNDETERMINED: 261008 reg11 ftir_1.csv has 858/866 exact zeros (min 0.0) but 261009 reg1
    # ftir_1.csv has none (min 0.086). None = not established; never applied.
    clip_negative_to_zero: bool | None = None
    verified: bool = False  # no generating code; parameters of PCA/annulus unknown


@dataclass(frozen=True)
class SilverV2Config:
    name: str = "silver_v2_engineering_default"
    qc: QCConfig = field(default_factory=QCConfig)
    baseline_detector: BaselineDetectorConfig = field(default_factory=BaselineDetectorConfig)
    enhanced: EnhancedQualityConfig = field(default_factory=EnhancedQualityConfig)
    subtraction: UpstreamSubtractionCompat = field(default_factory=UpstreamSubtractionCompat)
    quality_enabled: bool = (
        True  # False only for the benchmark's common-stage (decode + v1 flags) run
    )

    def canonical(self) -> str:
        d = asdict(self)
        d.pop("name")
        d["silver_v2_version"] = SILVER_V2_VERSION
        d["parser_version"] = PARSER_VERSION
        return json.dumps(d, sort_keys=True, separators=(",", ":"), default=list)

    @property
    def config_id(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()[:16]


# --------------------------------------------------------------------------- lab decision register
LAB_DECISIONS: dict[str, dict] = {
    "water_substrate_handling": {
        "status": PENDING,
        "silver_v2_behaviour": "no correction; h2o_roughness (3700-3900 cm^-1) stored as a metric",
        "source": "reports/phase4_scientific_validation.md section D",
    },
    "absorbance_thresholds": {
        "status": PENDING,
        "silver_v2_behaviour": "high 2.5 AU / negative -0.1 AU used for FLAGS only; values never altered",
        "source": "src/ftir_platform/silver.py AB_HIGH/AB_LOW; gold QCConfig",
    },
    "baseline_method": {
        "status": PENDING,
        "silver_v2_behaviour": "no baseline correction in Silver (Gold engineering default C_asls_l2 is separate)",
        "source": "src/ftir_platform/gold/configuration.py",
    },
    "edge_1200_1250_cm1": {
        "status": PENDING,
        "silver_v2_behaviour": "full 882-point axis kept; upstream corrected spectra drop < 1250 cm^-1 "
        "(16 points) - recorded as compat setting axis_low_cm1, not applied to stored spectra",
        "source": "Bronze ftir_<n>.csv axis (866 points, 3996.36-1250.65 cm^-1)",
    },
    "background_pixels": {
        "status": PENDING,
        "silver_v2_behaviour": "instrument background (ScRf, FPA_bkgd_positions.csv) is kept as recorded; "
        "no pixel-level background selection",
        "source": "Bronze FPA_bkgd_positions.csv (one background position per region)",
    },
    "vapour_reference": {
        "status": PENDING,
        "silver_v2_behaviour": "no vapour reference available; WATER_VAPOUR rule disabled",
        "source": "gold spectral_qc RULES['WATER_VAPOUR']",
    },
    "polymer_library_selection": {
        "status": PENDING,
        "silver_v2_behaviour": "no polymer labels in Silver; anomaly flags never become labels",
        "source": "CLAUDE.md Phase 5: production_library() empty until Q7",
    },
    "upstream_particle_subtraction": {
        "status": "BLOCKED_SOURCE_UNAVAILABLE",
        "silver_v2_behaviour": "corrected spectra NULL with explicit subtraction_status; see subtraction.py",
        "source": "github.com/GavinM00re/microplastic-dashboard-v4 -> HTTP 404 for this account",
    },
}
