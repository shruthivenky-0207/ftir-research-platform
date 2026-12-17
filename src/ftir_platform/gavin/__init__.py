"""Port of Gavin Moore's microplastic-dashboard-v4 calculation rules (particle level).

Source: github.com/GavinM00re/microplastic-dashboard-v4 (private), pinned commit
310f7e8389c59e3008a23f0c59a045132ab45bbf (2026-10-23). Read via the user's TAMU GitHub account.
Ported rules are behaviour-identical; parity is asserted against that commit's own computed outputs
(data/.cache/particles.parquet, samples.parquet) in scripts/gavin_parity.py.
"""

GAVIN_COMMIT = "310f7e8389c59e3008a23f0c59a045132ab45bbf"
GAVIN_REPO = "GavinM00re/microplastic-dashboard-v4"
RULES_VERSION = f"gavin_rules@{GAVIN_COMMIT[:7]}/port-1"
