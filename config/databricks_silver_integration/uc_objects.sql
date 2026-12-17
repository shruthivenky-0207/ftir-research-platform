-- Proposed Unity Catalog objects (created via CLI/API, listed here for review)
-- storage credential : ftir_silver_rw  -> arn:aws:iam::877955776261:role/databricks-uc-ftir-silver-rw
-- external location  : ftir_silver     -> s3://qsd-ftir-silver/            (read/write)
CREATE SCHEMA IF NOT EXISTS workspace.ftir_silver
  MANAGED LOCATION 's3://qsd-ftir-silver/delta/'
  COMMENT 'FTIR Silver: parsed, validated spectra (Delta). Source: workspace.ftir_bronze.raw_samples';
-- disposable staging for access tests (Files API, no compute):
CREATE EXTERNAL VOLUME IF NOT EXISTS workspace.ftir_silver.staging
  LOCATION 's3://qsd-ftir-silver/_staging/'
  COMMENT 'Disposable test/staging area; contents may be deleted';
