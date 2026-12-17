#!/bin/zsh
# Submit ONE one-time serverless run of the Silver pipeline and wait. Usage: run_silver_pipeline.sh <label> [pipeline args...]
set -uo pipefail
export DATABRICKS_CONFIG_PROFILE=${DATABRICKS_CONFIG_PROFILE:-HOUSE_OF_MINDS_FREE}
LABEL=$1; shift
PARAMS=$(python3 -c 'import json,sys;print(json.dumps(sys.argv[1:]))' --run-label "$LABEL" "$@")
J=$(mktemp); cat > $J <<JSON
{"run_name":"ftir-silver-opus ($LABEL)","performance_target":"STANDARD",
 "environments":[{"environment_key":"default","spec":{"environment_version":"3","dependencies":["h5py==3.16.0"]}}],
 "tasks":[{"task_key":"silver_opus","environment_key":"default",
   "spark_python_task":{"python_file":"/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/pipeline/silver_opus_pipeline.py","parameters":$PARAMS}}],
 "timeout_seconds":7200}
JSON
R=$(databricks jobs submit --json @$J --no-wait -o json | python3 -c "import sys,json;print(json.load(sys.stdin)['run_id'])"); rm -f $J
echo "run $R ($LABEL) submitted $(date -u +%T)"
while true; do s=$(databricks jobs get-run $R -o json | python3 -c "import sys,json;st=json.load(sys.stdin)['state'];print(st.get('life_cycle_state'),st.get('result_state') or '-')"); case "$s" in TERMINATED*|INTERNAL_ERROR*|SKIPPED*) break;; esac; sleep 20; done
T=$(databricks jobs get-run $R -o json | python3 -c "import sys,json;t=json.load(sys.stdin)['tasks'][0];print(t['run_id']);sys.stderr.write(f\"setup {t.get('setup_duration',0)//1000}s exec {t.get('execution_duration',0)//1000}s\n\")")
echo "final: $s"
databricks jobs get-run-output $T -o json | python3 -c "
import sys,json,re;j=json.load(sys.stdin)
if j.get('error'): print('ERROR:',j['error']); print(re.sub(r'\x1b\[[0-9;]*m','',(j.get('error_trace') or ''))[-1500:])
print(re.sub(r'\x1b\[[0-9;]*m','',(j.get('logs') or ''))[-1200:])"
