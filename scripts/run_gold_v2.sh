#!/bin/zsh
# Deploy code and run the Gold v2 build as ONE serverless task; waits and prints the result.
#   scripts/run_gold_v2.sh <label> [extra gold_v2_job.py args...]      (SKIP_DEPLOY=1 reuses uploaded code)
# Reads Bronze (read-only volume), Silver v2 staging and the Gavin release snapshot in the Gold sources volume;
# writes workspace.ftir_gold.* (s3://qsd-ftir-gold/delta/) and the dashboard bundle (s3://qsd-ftir-gold/dashboard/).
set -uo pipefail
export DATABRICKS_CONFIG_PROFILE=${DATABRICKS_CONFIG_PROFILE:-HOUSE_OF_MINDS_FREE}
LABEL=$1; shift
ROOT=${0:A:h:h}
WS=/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/pipeline_v2
if [[ -z ${SKIP_DEPLOY:-} ]]; then
  B=$(mktemp -d)
  (cd $ROOT/src && zip -qr $B/ftir_platform.zip ftir_platform -x '*__pycache__*' '*.egg-info*')
  databricks workspace mkdirs $WS
  databricks workspace import $WS/ftir_platform.zip --file $B/ftir_platform.zip --format RAW --overwrite
  databricks workspace import $WS/gold_v2_job.py --file $ROOT/databricks/gold_v2_job.py --format RAW --overwrite
  echo "deployed code sha256 $(shasum -a 256 $B/ftir_platform.zip | cut -c1-16)"; rm -rf $B
fi
PARAMS=$(python3 -c 'import json,sys;print(json.dumps(sys.argv[1:]))' --label $LABEL "$@")
J=$(mktemp); cat > $J <<JSON
{"run_name":"ftir-gold-v2 ($LABEL)","performance_target":"STANDARD",
 "environments":[{"environment_key":"default","spec":{"environment_version":"4",
   "dependencies":["pyyaml==6.0.3"]}}],
 "tasks":[{"task_key":"gold_v2","environment_key":"default",
   "max_retries":0,
   "spark_python_task":{"python_file":"$WS/gold_v2_job.py","parameters":$PARAMS}}],
 "timeout_seconds":3600}
JSON
R=$(databricks jobs submit --json @$J --no-wait -o json | python3 -c "import sys,json;print(json.load(sys.stdin)['run_id'])"); rm -f $J
echo "run_id $R (gold/$LABEL) submitted $(date -u +%FT%TZ)"
while true; do s=$(databricks jobs get-run $R -o json | python3 -c "import sys,json;st=json.load(sys.stdin)['state'];print(st.get('life_cycle_state'),st.get('result_state') or '-')"); case "$s" in TERMINATED*|INTERNAL_ERROR*|SKIPPED*) break;; esac; sleep 20; done
T=$(databricks jobs get-run $R -o json | python3 -c "import sys,json;t=json.load(sys.stdin)['tasks'][0];print(t['run_id']);sys.stderr.write(f\"setup {t.get('setup_duration',0)//1000}s exec {t.get('execution_duration',0)//1000}s\n\")")
echo "final: $s (run_id $R, task run $T)"
databricks jobs get-run-output $T -o json | python3 -c "
import sys,json,re;j=json.load(sys.stdin)
if j.get('error'): print('ERROR:',j['error']); print(re.sub(r'\x1b\[[0-9;]*m','',(j.get('error_trace') or ''))[-4000:])
print(re.sub(r'\x1b\[[0-9;]*m','',(j.get('logs') or ''))[-6000:])"
mkdir -p $ROOT/reports/gold_v2
databricks fs cp dbfs:/Volumes/workspace/ftir_gold/dashboard/reports/gold_$LABEL.json $ROOT/reports/gold_v2/gold_$LABEL.json --overwrite 2>/dev/null && echo "report -> reports/gold_v2/gold_$LABEL.json"
echo "$R gold $LABEL $s $(date -u +%FT%TZ)" >> $ROOT/reports/gold_v2/run_ids.log
