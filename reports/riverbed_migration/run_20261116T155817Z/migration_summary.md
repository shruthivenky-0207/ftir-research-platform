# Riverbed Sediment Data: Drive -> Bronze migration summary

- Final status: **PARTIAL**
- Destination: `s3://qsd-ftir-bronze/raw/ftir_samples/source=gdrive_riverbed_sediment/batch=20261116/`
- Started: 2026-11-16T15:58:17Z  Generated: 2026-11-16T20:49:03+00:00
- Source: 241890 files, 186,896,960,437 bytes
- Verified in S3: 241888 files, 186,895,742,488 bytes
- Key collisions: 0; naming exceptions: 1876

| transfer_status | files |
|---|---|
| FAILED | 1 |
| SKIPPED_GOOGLE_NATIVE | 1 |
| UPLOADED_VERIFIED | 241888 |

Resume: re-run the same command; verified objects are skipped (If-None-Match, never overwrites). Pending/failed rows are listed in transfer_errors.csv.
