#!/bin/zsh
# Deploy Silver v2 code to the FTIR workspace and run ONE serverless task, waiting for completion.
#
#   scripts/run_silver_v2.sh <task> <label> [extra job args...]
#     task: process | validate | evaluate | bench | optest
#   env: OUT (default fixture root), MANIFEST (local csv), SKIP_DEPLOY=1 to reuse the uploaded code
#
# Outputs land under the Silver STAGING volume (s3://qsd-ftir-silver/_staging/silver_v2/...), never in
# the published workspace.ftir_silver tables. Bronze is read through the read-only volume.
set -uo pipefail
export DATABRICKS_CONFIG_PROFILE=${DATABRICKS_CONFIG_PROFILE:-HOUSE_OF_MINDS_FREE}
TASK=$1; LABEL=$2; shift 2
ROOT=${0:A:h:h}
WS=/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/pipeline_v2
VOL=/Volumes/workspace/ftir_silver/staging/silver_v2
OUT=${OUT:-$VOL/fixture36}
[[ $TASK == optest ]] && OUT=${OUT_OPTEST:-$VOL/optest}
MANIFEST=${MANIFEST:-$ROOT/config/silver_v2/fixture36_manifest.csv}
MAN_REMOTE=$VOL/manifests/${MANIFEST:t}

if [[ -z ${SKIP_DEPLOY:-} ]]; then
  B=$(mktemp -d)
  (cd $ROOT/src && zip -qr $B/ftir_platform.zip ftir_platform -x '*__pycache__*' '*.egg-info*')
  databricks workspace mkdirs $WS
  databricks workspace import $WS/ftir_platform.zip --file $B/ftir_platform.zip --format RAW --overwrite
  databricks workspace import $WS/silver_v2_job.py --file $ROOT/databricks/silver_v2_job.py --format RAW --overwrite
  databricks fs mkdir dbfs:$VOL/manifests && databricks fs cp $MANIFEST dbfs:$MAN_REMOTE --overwrite
  echo "deployed code sha256 $(shasum -a 256 $B/ftir_platform.zip | cut -c1-16) to $WS"; rm -rf $B
fi

PARAMS=$(python3 -c 'import json,sys;print(json.dumps(sys.argv[1:]))' --task $TASK --label $LABEL --manifest $MAN_REMOTE --out $OUT "$@")
J=$(mktemp); cat > $J <<JSON
{"run_name":"ftir-silver-v2 $TASK ($LABEL)","performance_target":"STANDARD",
 "environments":[{"environment_key":"default","spec":{"environment_version":"3","dependencies":["h5py==3.16.0"]}}],
 "tasks":[{"task_key":"silver_v2_$TASK","environment_key":"default",
   "spark_python_task":{"python_file":"$WS/silver_v2_job.py","parameters":$PARAMS}}],
 "timeout_seconds":10800}
JSON
R=$(databricks jobs submit --json @$J --no-wait -o json | python3 -c "import sys,json;print(json.load(sys.stdin)['run_id'])"); rm -f $J
echo "run_id $R ($TASK/$LABEL) submitted $(date -u +%FT%TZ) -> $OUT"
while true; do s=$(databricks jobs get-run $R -o json | python3 -c "import sys,json;st=json.load(sys.stdin)['state'];print(st.get('life_cycle_state'),st.get('result_state') or '-')"); case "$s" in TERMINATED*|INTERNAL_ERROR*|SKIPPED*) break;; esac; sleep 20; done
T=$(databricks jobs get-run $R -o json | python3 -c "import sys,json;t=json.load(sys.stdin)['tasks'][0];print(t['run_id']);sys.stderr.write(f\"setup {t.get('setup_duration',0)//1000}s exec {t.get('execution_duration',0)//1000}s\n\")")
echo "final: $s (run_id $R, task run $T)"
databricks jobs get-run-output $T -o json | python3 -c "
import sys,json,re;j=json.load(sys.stdin)
if j.get('error'): print('ERROR:',j['error']); print(re.sub(r'\x1b\[[0-9;]*m','',(j.get('error_trace') or ''))[-3000:])
print(re.sub(r'\x1b\[[0-9;]*m','',(j.get('logs') or ''))[-6000:])"
mkdir -p $ROOT/reports/silver_v2
databricks fs cp dbfs:$OUT/_reports/${TASK}_${LABEL}.json $ROOT/reports/silver_v2/${TASK}_${LABEL}.json --overwrite 2>/dev/null \
  && echo "report -> reports/silver_v2/${TASK}_${LABEL}.json"
echo "$R $TASK $LABEL $s $(date -u +%FT%TZ)" >> $ROOT/reports/silver_v2/run_ids.log
