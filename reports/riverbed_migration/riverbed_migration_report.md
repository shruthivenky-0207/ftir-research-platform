# Riverbed Sediment Data: Drive -> S3 Bronze migration

**Final status: COMPLETE for every binary file (241,889 / 241,889 verified).** One Google-native document can't be copied byte-for-byte and is waiting for a decision on how to export it.

## Result
| Item | Value |
|---|---|
| Source | Drive folder `1M_8YRX2uhG1SrTz3JLXmBqsfscDnogLw` ("Riverbed Sediment Data", owner jsmolen82; read-only access) |
| Source inventory | 241,890 files, 186,896,960,437 bytes; 1 Google-native, 0 shortcuts, 0 download-blocked |
| Destination | `s3://qsd-ftir-bronze/raw/ftir_samples/source=gdrive_riverbed_sediment/batch=20261116/` (us-east-1) |
| Verified in Bronze | **241,889 objects, 186,896,947,699 bytes**: exactly the source minus the Google-native document (12,738 B) |
| Largest file | `260921_RN206-2_Rep3.zip`, 158,659,763,173 B, full-object CRC64NVME checked by S3, SHA-256 and Drive MD5 matched |
| Key collisions | 0 |
| Naming exceptions | 1,876 files get a deterministic `__<driveId>` suffix (sibling names collided, e.g. two `260309_Trinity_Dallas2` folders). Listed in `migration_manifest.csv` (`naming_exception`) |
| Pending | `250407_Buffalo_Bayou/Buffalo_Bayou_reg1/old_FTIRs/ftir_161` (Google-native, 12,738 B): needs an export decision |
| Failed | 0. One PNG hit a transient `IncompleteRead` and was retried successfully with a full S3 byte re-hash |

## Integrity method
- Every file was streamed from Drive to S3 on EC2. No dataset bytes passed through the workstation.
- The SHA-256 of the downloaded bytes was compared with Drive's MD5, and the run would have stopped on any mismatch.
- Uploads below 5 GiB were sent with `x-amz-checksum-sha256`, so S3 rejects any upload whose bytes differ. The zip went as a multipart upload with a full-object CRC64NVME.
- After each upload, the stored checksum, size and checksum type were checked. About 1% of files (chosen by hash), plus the retried file, were also re-downloaded and re-hashed.
- Every write sent `If-None-Match: *`, so nothing was overwritten. Re-running is idempotent.
- An independent check from the workstation found that the object count, total bytes and zip checksum match the EC2 reports.

## Runs
| Run (UTC) | Instance | Outcome |
|---|---|---|
| 05:39-06:27 | i-07e6d551b723498e7 | BLOCKED: the serial inventory hit the 90-minute deadline; 0 files |
| 07:33-09:35 | i-0c715c43494da6a62 | BLOCKED: process killed (exit 137) during the inventory. Likely cause: the duplicate-annotation step needed time and memory proportional to the file count squared. Not proven, because the kernel log was lost with the instance |
| 15:58-20:49 | i-0709c5d89cfb39b0a | 241,888 verified, 1 FAILED (transient), 1 Google-native skipped. Inventory 5 min, small files about 2.5 h, zip about 2.3 h |
| 21:03-21:10 | i-02622cf2f448c8ea7 | Retry of the 1 failed file: UPLOADED_VERIFIED |
| 21:14 | - | `cleanup.sh` run: role, profile, SSM token and bundle deleted, and verified absent |

All instances were m7i-flex.large (IMDSv2, encrypted gp3, no SSH, default security group, self-terminating).

## Code changes
- `scripts/migrate_drive_to_s3.py`:
  - per-level parallel inventory with progress logging
  - duplicate annotation in linear time (the fix for the second run's failure)
  - retries on Drive 403 quota errors and on socket timeouts
  - options `--dest-prefix`, `--max-file-bytes`, `--inventory-path`, `--report-path` and `--list-workers`
  - `__<driveId>` naming for sibling-name collisions
- `scripts/build_migration_artifacts.py`: the six audit artifacts. It never reports COMPLETE for an empty inventory.
- `config/ec2_migration/riverbed_{user_data,full_user_data,retry_user_data}.sh` and `riverbed_role_policy.json`.

## Artifacts (durable)
- Run with no deadline: `s3://qsd-ftir-bronze/_manifests/migrations/riverbed_sediment/20261116T155817Z/`. It holds `source_inventory.jsonl`, `destination_inventory.jsonl`, `migration_manifest.csv`, `transfer_errors.csv`, `verification_report.json`, `migration_summary.md`, `google_drive_inventory.csv`, `s3_migration_report.csv` and the logs.
- Retry: `.../20261116T210356Z_retry/`. Blocked runs: `.../20261116T053924Z/` and `.../20261116T073330Z/`.
- Local copy: `reports/riverbed_migration/run_20261116T155817Z/`, which is missing `source_inventory.jsonl` because that download failed.

## Cost (estimate at list prices)
| Item | Estimate |
|---|---|
| EC2 m7i-flex.large, about 7.8 h in total | about $0.75 |
| EBS gp3 (400 GB for about 6.9 h, plus small volumes) | about $0.30 |
| S3 PUT/multipart (about 242k objects) | about $1.25 |
| S3 HEAD/GET (resume checks, 1% re-hash) | about $0.20 |
| Data transfer (Drive -> EC2 in, EC2 -> S3 in-region) | $0 |
| **One-time total** | **about $2.50** |
| Ongoing Bronze storage, 186.9 GB S3 Standard | about $4.30 / month |

## Notes and follow-ups
1. **Google-native document:** decide whether to export `ftir_161` (e.g. to PDF or Office format) or leave it out.
2. **Overlap with Phase 2 data:** some sample names may also exist in the Phase 2 Bronze data (`raw/ftir_samples/<sample>/`). This batch sits under its own `source=`/`batch=` prefix, so nothing collided. Identical copies can be found by SHA-256 later.
3. **Silver:** these files are not yet in Silver/Gold. The Silver pipeline was not run, as agreed.
4. **Bronze protection:** the policy `ftir-bronze-raw-protection-v2` was not changed, and no existing Bronze object was modified.
