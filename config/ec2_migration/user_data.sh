#!/bin/bash
# FTIR Phase 2 one-shot migration runner. Contains NO secrets. Terminates itself when done.
set -uo pipefail
RUN=s3://qsd-ftir-scripts/phase2/runs/$(date -u +%Y%m%dT%H%M%SZ)
export AWS_DEFAULT_REGION=us-east-1 HOME=/root
log(){ echo "$(date -u +%T) $*" >> /var/log/ftir.log; }
finish(){ aws s3 cp /var/log/ftir.log $RUN/ftir.log --quiet; aws s3 cp /opt/ftir/reports/s3_migration_report.csv $RUN/s3_migration_report.csv --quiet; aws s3 cp /opt/ftir/reports/migration_run.log $RUN/migration_run.log --quiet; shred -u /opt/ftir/config/secrets/gdrive_token.json 2>/dev/null; log DONE; aws s3 cp /var/log/ftir.log $RUN/ftir.log --quiet; shutdown -h now; }
trap finish EXIT
log "start; run prefix $RUN"; echo "$RUN" > /tmp/run_prefix
dnf install -y -q python3.12 python3.12-pip >/dev/null 2>&1 || dnf install -y -q python3.11 python3.11-pip >/dev/null 2>&1
PY=$(command -v python3.12 || command -v python3.11); log "python $($PY --version 2>&1)"
mkdir -p /opt/ftir && cd /opt/ftir && aws s3 cp s3://qsd-ftir-scripts/phase2/bundle/bundle.tgz - | tar xz
$PY -m venv .venv && .venv/bin/pip install -q -r requirements.txt >> /var/log/ftir.log 2>&1; log "deps installed"
mkdir -p config/secrets && umask 077 && aws ssm get-parameter --name /ftir/phase2/gdrive_token --with-decryption --query Parameter.Value --output text > config/secrets/gdrive_token.json; log "token fetched ($(wc -c < config/secrets/gdrive_token.json) bytes)"
( while sleep 60; do aws s3 cp reports/migration_run.log $RUN/migration_run.log --quiet; aws s3 cp /var/log/ftir.log $RUN/ftir.log --quiet; done ) &
env -u AWS_PROFILE PYTHONPATH=src timeout 5h .venv/bin/python -u scripts/migrate_drive_to_s3.py --reuse-inventory --workers 32 --verify full > reports/migration_run.log 2>&1
log "migration exit $?"
