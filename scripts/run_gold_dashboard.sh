#!/bin/zsh
# Run the FTIR dashboard locally from the latest Gold bundle.
#   scripts/run_gold_dashboard.sh [port]          (default port 8502, bound to 127.0.0.1 only)
# 1. reads CURRENT.json from the Gold dashboard volume (Databricks login, profile HOUSE_OF_MINDS_FREE)
# 2. downloads + SHA-256-verifies + extracts the bundle only when it changed (data/gold/dashboard_bundle_gold/)
# 3. rebuilds the app folder and starts Streamlit from build/.venv-gold-dashboard
# Offline: if Databricks is unreachable, the last verified local bundle is used.
set -uo pipefail
ROOT=${0:A:h:h}
PORT=${1:-8502}
export DATABRICKS_CONFIG_PROFILE=${DATABRICKS_CONFIG_PROFILE:-HOUSE_OF_MINDS_FREE}
VOL=dbfs:/Volumes/workspace/ftir_gold/dashboard
B=$ROOT/data/gold/dashboard_bundle_gold
ENV=$ROOT/build/.venv-gold-dashboard
mkdir -p $B
TMP=$(mktemp -d)
if databricks fs cp $VOL/CURRENT.json $TMP/CURRENT.json --overwrite >/dev/null 2>&1; then
  NEW=$(python3 -c "import json;print(json.load(open('$TMP/CURRENT.json'))['run_tag'])")
  HAVE=$( [ -f $B/CURRENT.json ] && python3 -c "import json;print(json.load(open('$B/CURRENT.json'))['run_tag'])" || echo none)
  if [[ $NEW != $HAVE || ! -f $B/data/.cache/particles.parquet ]]; then
    echo "downloading Gold bundle $NEW (was: $HAVE)"
    databricks fs cp $VOL/bundles/$NEW.tar $TMP/bundle.tar --overwrite >/dev/null || { echo "download failed"; exit 1; }
    EXP=$(python3 -c "import json;print(json.load(open('$TMP/CURRENT.json'))['archive_sha256'])")
    GOT=$(shasum -a 256 $TMP/bundle.tar | cut -d' ' -f1)
    [[ $EXP == $GOT ]] || { echo "SHA-256 mismatch: refusing bundle"; exit 1; }
    rm -rf $B.new && mkdir -p $B.new && tar -xf $TMP/bundle.tar -C $B.new && cp $TMP/CURRENT.json $B.new/
    rm -rf $B && mv $B.new $B
    echo "bundle $NEW verified (sha256 ${GOT:0:16}) and extracted"
  else
    echo "local bundle $HAVE is current"
  fi
else
  [[ -f $B/data/.cache/particles.parquet ]] || { echo "no local bundle and Databricks unreachable: run 'databricks auth login --profile HOUSE_OF_MINDS_FREE'"; exit 1; }
  echo "Databricks unreachable; using last verified local bundle"
fi
rm -rf $TMP
[[ -x $ENV/bin/streamlit ]] || { uv venv $ENV --python 3.12 -q && VIRTUAL_ENV=$ENV uv pip install -q -r $ROOT/apps/ftir_gold_dashboard/requirements.txt; }
$ROOT/scripts/build_gold_app.sh >/dev/null
echo "dashboard: http://127.0.0.1:$PORT"
cd $ROOT/build/ftir-gold-dashboard && FTIR_GOLD_BUNDLE_DIR=$B FTIR_GOLD_CACHE=$ROOT/build/.gold_cache FTIR_WORKSPACE_DIR=$ROOT/data/workspace \
  exec $ENV/bin/streamlit run app.py --server.address 127.0.0.1 --server.port $PORT --server.headless true \
  --browser.gatherUsageStats false
