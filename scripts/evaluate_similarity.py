"""Leave-one-out nearest-neighbour label agreement for the spectral similarity index.

For a seeded random sample of identified microplastics (quality >= 0.5, confidence > 0.5, plastic), find the most
similar other spectrum and record whether its classifier polymer label matches the query's label.

This measures CONSISTENCY between spectral similarity and the classifier's labels. The labels are predictions,
not ground truth, so agreement is not accuracy. Two settings:
  any_other      exclude only the query particle itself
  other_sample   exclude every particle from the query's sample (guards against near-duplicate fragments)

Usage: GOLD_PARTICLE_DIR=<bundle>/data PYTHONPATH=src:dashboard python scripts/evaluate_similarity.py [n] [out_dir]
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from ftir_platform.gavin import rules as R
from ftir_platform.identification.similarity_index import INDEX_VERSION, IndexConfig


def main(n: int = 2000, out_dir: str = "reports/similarity", seed: int = 20261130) -> dict:
    from data import particle_loader as P
    from data import similarity as S

    results, setup = {}, {}
    for name, cfg, methods in (("absorbance", IndexConfig(), ("pearson", "cosine")),
                               ("first_derivative", IndexConfig(derivative=True), ("pearson",))):  # fmt: skip
        idx, meta, stats = S.load_or_build(cfg)
        likely = R.likely_microplastic_mask(
            meta.assign(quality_available=meta["spectral_quality"].notna())
        ).to_numpy()
        pool = np.flatnonzero(likely)
        rng = np.random.default_rng(seed)
        q_rows = np.sort(rng.choice(pool, size=min(n, len(pool)), replace=False))
        labels = meta["polymer"].to_numpy(object)
        samples = meta["sample"].to_numpy(object)
        pool_p = meta.loc[likely, "polymer"].value_counts(normalize=True)
        setup[name] = {
            "config_id": cfg.config_id,
            "indexed": stats["indexed"],
            "queries": len(q_rows),
            "chance_agreement": round(float((pool_p**2).sum()), 4),
        }
        for m in methods:
            t = time.time()
            hit = {"any_other": 0, "other_sample": 0}
            per_poly: dict[str, list[int]] = {}
            for i in q_rows:
                y = np.asarray(idx.X[i], dtype=np.float64)
                s = idx.scores(y)[m].copy()
                s[~likely] = np.nan  # neighbours drawn from identified microplastics only
                s[i] = np.nan
                j = int(np.nanargmax(s))
                hit["any_other"] += labels[j] == labels[i]
                s[samples == samples[i]] = np.nan
                j2 = int(np.nanargmax(s))
                ok2 = labels[j2] == labels[i]
                hit["other_sample"] += ok2
                per_poly.setdefault(labels[i], []).append(int(ok2))
            k = len(q_rows)
            results[f"{name}:{m}"] = {
                "top1_agreement_any_other": round(hit["any_other"] / k, 4),
                "top1_agreement_other_sample": round(hit["other_sample"] / k, 4),
                "per_polymer_other_sample": {p: {"n": len(v), "agreement": round(float(np.mean(v)), 3)}
                                             for p, v in sorted(per_poly.items(), key=lambda x: -len(x[1]))},
                "seconds": round(time.time() - t, 1),
            }  # fmt: skip
            print(name, m, results[f"{name}:{m}"]["top1_agreement_any_other"],
                  results[f"{name}:{m}"]["top1_agreement_other_sample"], flush=True)  # fmt: skip
    report = {"index_version": INDEX_VERSION, "dataset_build": P.provenance()["gold_run"], "seed": seed,
              "setup": setup, "results": results, "note": "spectral angle ranks identically to cosine (angle = arccos)",
              "caveat": "Agreement with classifier labels (predictions), not accuracy against ground truth.",
              "written_at": datetime.now(UTC).isoformat(timespec="seconds")}  # fmt: skip
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "nn_label_agreement.json").write_text(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    main(
        int(sys.argv[1]) if len(sys.argv) > 1 else 2000,
        sys.argv[2] if len(sys.argv) > 2 else "reports/similarity",
    )
