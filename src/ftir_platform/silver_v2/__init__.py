"""Silver v2: tile-grain, columnar Bronze -> Silver processing with explainable quality metrics.

Pure numpy / pyarrow (no Spark imports) so every function runs unchanged in a Databricks task,
in a local test, or inside mapInArrow on an executor.

Modules
  config       versioned processing configuration + lab-approval register + upstream-compat settings
  baseline     exact reproductions of the EXISTING detectors (Silver v1 flags, dashboard anomaly scores)
  quality      enhanced, explainable spectrum / tile / sample quality metrics (EXPERIMENTAL rules)
  subtraction  upstream particle background-subtraction compatibility layer (status-driven)
  tile         one Bronze object -> Arrow record batches for every Silver v2 table
"""

SILVER_V2_VERSION = "ftir_platform.silver_v2/2.0.0"
