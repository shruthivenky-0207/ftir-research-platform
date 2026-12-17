#!/bin/bash
# Riverbed Sediment Data (Drive folder 1M_8YRX2uhG1SrTz3JLXmBqsfscDnogLw) -> Bronze, run on EC2.
# Contains NO secrets. RETRY run: only rows in retry_inventory.csv (bundled). 2 h safety power-off.
set -uo pipefail
HALT=$(( $(date +%s) + 7200 ))
FOLDER=1M_8YRX2uhG1SrTz3JLXmBqsfscDnogLw
BUCKET=qsd-ftir-bronze
DEST=raw/ftir_samples/source=gdrive_riverbed_sediment/batch=20261116
RUN=s3://qsd-ftir-bronze/_manifests/migrations/riverbed_sediment/$(date -u +%Y%m%dT%H%M%SZ)_retry
STARTED=$(date -u +%FT%TZ)
export AWS_DEFAULT_REGION=us-east-1 HOME=/root
# Safety net: power off at HALT no matter what happens below.
shutdown -h +120 >/dev/null 2>&1  # safety net: 2 h
log(){ echo "$(date -u +%T) $*" >> /var/log/ftir.log; }
push(){ aws s3 cp /var/log/ftir.log $RUN/ftir.log --quiet; aws s3 cp /opt/ftir/r/ $RUN/ --recursive --quiet --exclude 'staging/*'; }
finish(){
  log "building artifacts"
  cd /opt/ftir && env -u AWS_PROFILE PYTHONPATH=src .venv/bin/python scripts/build_migration_artifacts.py \
    --inventory r/google_drive_inventory.csv --report r/s3_migration_report.csv \
    --bucket $BUCKET --dest-prefix $DEST --out r --started "$STARTED" \
    --instance-type "$(curl -s -H "X-aws-ec2-metadata-token: $(curl -s -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' http://169.254.169.254/latest/api/token)" http://169.254.169.254/latest/meta-data/instance-type)" >> /var/log/ftir.log 2>&1
  shred -u /opt/ftir/config/secrets/gdrive_token.json 2>/dev/null
  { echo "--- memory"; free -m; echo "--- kernel log (OOM check)"; dmesg | grep -iE "oom|killed process" | tail -10; } >> /var/log/ftir.log 2>&1
  log "DONE ended=$(date -u +%FT%TZ)"; push; shutdown -h now
}
trap finish EXIT
log "start $STARTED run=$RUN halt=$(date -u -d @$HALT +%T)"
echo "$RUN" > /tmp/run_prefix
dnf install -y -q python3.12 python3.12-pip >/dev/null 2>&1
mkdir -p /opt/ftir/r && cd /opt/ftir && aws s3 cp s3://qsd-ftir-scripts/phase2/bundle/bundle.tgz - | tar xz
python3.12 -m venv .venv && .venv/bin/pip install -q -r requirements.txt >> /var/log/ftir.log 2>&1; log "deps installed"
mkdir -p config/secrets && (umask 077 && aws ssm get-parameter --name /ftir/phase2/gdrive_token --with-decryption --query Parameter.Value --output text > config/secrets/gdrive_token.json)
log "token fetched ($(wc -c < config/secrets/gdrive_token.json) bytes)"
cp /opt/ftir/retry_inventory.csv r/google_drive_inventory.csv
( while sleep 60; do push; done ) &
env -u AWS_PROFILE PYTHONPATH=src \
  .venv/bin/python -u scripts/migrate_drive_to_s3.py --folder-id $FOLDER --bucket $BUCKET \
  --dest-prefix $DEST --workers 2 --verify full --reuse-inventory \
  --inventory-path r/google_drive_inventory.csv \
  --report-path r/s3_migration_report.csv > r/migration_run.log 2>&1
log "migration exit $?"
