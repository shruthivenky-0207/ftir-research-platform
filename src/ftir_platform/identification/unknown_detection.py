"""Decision layer: Top-K evidence -> one explicit, conservative outcome per spectrum.

Outcomes (first-class, never hidden in logs):
  CANDIDATE_POLYMER / CANDIDATE_NONPLASTIC  provisional candidates, NOT validated identifications
  AMBIGUOUS                                 competing materials or methods disagree
  UNKNOWN                                   no reference is similar enough / no threshold / no library
  UNCLASSIFIABLE_QUALITY                    input failed QC or can't be compared numerically
  PROCESSING_FAILURE                        exception while matching (recorded, retryable)

There is NO probability or confidence percentage: scores are uncalibrated similarities.
Material aggregation uses the BEST reference per material (max for higher-is-better metrics),
so materials with many library entries gain no advantage from their count.
"""

from __future__ import annotations

import numpy as np

from .configuration import IDENT_VERSION, MatchingConfig
from .reference_library import ReferenceLibrary
from .spectral_matching import HIGHER_IS_BETTER, score_matrix, top_k

SCORE_SEMANTICS = "uncalibrated similarity score; not a probability of correct identification"
STATES = ("CANDIDATE_POLYMER", "CANDIDATE_NONPLASTIC", "AMBIGUOUS", "UNKNOWN",
          "UNCLASSIFIABLE_QUALITY", "PROCESSING_FAILURE")  # fmt: skip


def material_scores(row: np.ndarray, refs, method: str) -> dict[str, float]:
    best: dict[str, float] = {}
    hib = HIGHER_IS_BETTER[method]
    for j, r in enumerate(refs):
        s = row[j]
        if not np.isfinite(s):
            continue
        if r.material not in best or (s > best[r.material] if hib else s < best[r.material]):
            best[r.material] = float(s)
    return best


def _best_material(ms: dict[str, float], method: str) -> list[tuple[str, float]]:
    return sorted(
        ms.items(), key=lambda kv: ((-kv[1] if HIGHER_IS_BETTER[method] else kv[1]), kv[0])
    )


def identify(spectrum_ids: list[str], queries: np.ndarray, axis: np.ndarray, qc_status: list[str],
             library: ReferenceLibrary, cfg: MatchingConfig, mode: str = "absorbance",
             engineering_mode: bool = False) -> tuple[list[dict], list[dict]]:  # fmt: skip
    """Returns (match_records, decision_records). engineering_mode=True is REQUIRED to emit
    candidate states from a library that is not approved for identification (test fixtures)."""
    cfg.validate()
    axis = np.asarray(axis, float)
    common = {"match_config_id": cfg.config_id, "ident_version": IDENT_VERSION,
              "library": library.name, "library_version": library.version,
              "library_approved": library.approved_for_identification}  # fmt: skip
    from .spectral_matching import build_mask

    mask = build_mask(axis, cfg.mask_ranges)
    try:
        mat, refs, rejected = library.aligned_matrix(axis, mode, mask, cfg.min_overlap_points,
                                                     cfg.require_same_mode)  # fmt: skip
        scores, overlap, qreasons = score_matrix(queries, mat, axis, cfg)
    except Exception as e:  # noqa: BLE001 - becomes a first-class outcome
        dec = [{"spectrum_id": s, "state": "PROCESSING_FAILURE", "material": None, "category": None,
                "rationale": [f"{type(e).__name__}: {e}"[:300]], "retry_eligible": True,
                "validated": False, "score_semantics": SCORE_SEMANTICS, **common} for s in spectrum_ids]  # fmt: skip
        return [], dec
    ref_ids = [r.ref_id for r in refs]
    matches, decisions = [], []
    for i, sid in enumerate(spectrum_ids):
        why: list[str] = []
        state, material, category = None, None, None
        if qc_status[i] not in cfg.allowed_qc_status:
            state, why = "UNCLASSIFIABLE_QUALITY", [f"QC_STATUS_{qc_status[i]}"]
        elif qreasons[i]:
            state, why = "UNCLASSIFIABLE_QUALITY", list(qreasons[i])
        # reference-level Top-K evidence, recorded for every comparable spectrum
        if state is None:
            for meth in cfg.methods:
                for rank, j in enumerate(top_k(scores[meth][i], ref_ids, meth, cfg.top_k), 1):
                    r = refs[j]
                    matches.append({"spectrum_id": sid, "ref_id": r.ref_id, "material": r.material,
                                    "category": r.category, "method": meth,
                                    "raw_score": float(scores[meth][i, j]),
                                    "score_direction": "higher_better" if HIGHER_IS_BETTER[meth] else "lower_better",
                                    "rank": rank, "overlap_points": int(overlap[i, j]),
                                    "qc_status": qc_status[i], **common})  # fmt: skip
        evidence: dict = {"n_references_compared": len(refs), "rejected_references": rejected}
        if state is None and not refs:
            state, why = "UNKNOWN", ["NO_VALID_REFERENCES"]
        if state is None:
            per_method = {
                m: _best_material(material_scores(scores[m][i], refs, m), m) for m in cfg.methods
            }
            pm = per_method[cfg.primary_method]
            top_mat, top_s = pm[0]
            margin = abs(top_s - pm[1][1]) if len(pm) > 1 else None
            agree = len({v[0][0] for v in per_method.values() if v}) == 1
            evidence.update(
                primary_method=cfg.primary_method,
                top_material=top_mat,
                top_score=top_s,
                material_margin=margin,
                methods_agree=agree,
            )
            passes = cfg.min_score is not None and (
                top_s >= cfg.min_score
                if HIGHER_IS_BETTER[cfg.primary_method]
                else top_s <= cfg.min_score
            )
            if cfg.min_score is None:
                state, why = "UNKNOWN", ["NO_ACCEPTANCE_THRESHOLD_CONFIGURED"]
            elif not passes:
                state, why = "UNKNOWN", [f"BELOW_MIN_SCORE({top_s:.4f} vs {cfg.min_score})"]
            elif cfg.require_method_agreement and not agree:
                state, why = (
                    "AMBIGUOUS",
                    [
                        "METHODS_DISAGREE:"
                        + ",".join(f"{m}={v[0][0]}" for m, v in per_method.items() if v)
                    ],
                )
            elif cfg.min_margin is not None and margin is not None and margin < cfg.min_margin:
                state, why = (
                    "AMBIGUOUS",
                    [
                        f"MARGIN_BELOW_MIN({margin:.4f} vs {cfg.min_margin})",
                        f"runner_up={pm[1][0]}",
                    ],
                )
            else:
                cat = next(r.category for r in refs if r.material == top_mat)
                if not (library.approved_for_identification or engineering_mode):
                    state, why = "UNKNOWN", ["LIBRARY_NOT_APPROVED_FOR_IDENTIFICATION"]
                else:
                    state = "CANDIDATE_POLYMER" if cat == "polymer" else "CANDIDATE_NONPLASTIC"
                    material, category = top_mat, cat
                    why = [
                        "PASSED_ENGINEERING_GATES"
                        + ("(engineering_mode)" if engineering_mode else "")
                    ]
        decisions.append({"spectrum_id": sid, "state": state, "material": material, "category": category,
                          "rationale": why, "evidence": evidence, "retry_eligible": False,
                          "validated": False, "score_semantics": SCORE_SEMANTICS, **common})  # fmt: skip
    return matches, decisions
