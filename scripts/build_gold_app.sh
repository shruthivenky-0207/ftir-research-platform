#!/bin/zsh
# Assemble the deployable FTIR Gold dashboard (Databricks App source folder) under build/ftir-gold-dashboard/.
#   launcher + Gold bundle loader   apps/ftir_gold_dashboard/{app.py,gold_bundle.py,app.yaml,requirements.txt,.streamlit}
#   lab explorer                    dashboard/  -> lab_explorer/   (no local data, no demo samples)
#   library used by the explorer    src/ftir_platform/{opus.py,gold/,identification/,gavin/} -> src/ftir_platform/
# Data is NOT copied: the app downloads the CURRENT Gold bundle from /Volumes/workspace/ftir_gold/dashboard.
set -euo pipefail
ROOT=${0:A:h:h}
OUT=$ROOT/build/ftir-gold-dashboard
rm -rf $OUT && mkdir -p $OUT
A=$ROOT/apps/ftir_gold_dashboard
cp -R $A/app.py $A/gold_bundle.py $A/app.yaml $A/requirements.txt $A/.streamlit $OUT/
rsync -a --exclude '__pycache__' --exclude 'demo_samples' --exclude 'README.md' $ROOT/dashboard/ $OUT/lab_explorer/
mkdir -p $OUT/src/ftir_platform
cp $ROOT/src/ftir_platform/__init__.py $ROOT/src/ftir_platform/opus.py $OUT/src/ftir_platform/
rsync -a --exclude "__pycache__" $ROOT/src/ftir_platform/gold $ROOT/src/ftir_platform/identification $ROOT/src/ftir_platform/gavin $OUT/src/ftir_platform/
mkdir -p $OUT/reports/similarity && cp $ROOT/reports/similarity/*.json $OUT/reports/similarity/ 2>/dev/null || true  # evaluation shown in-app
find $OUT -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
# guard: no secrets, no lab data files in the app source
if find $OUT \( -name '*.env' -o -name '*secret*' -o -name '*token*' -o -name '*.parquet' -o -name '*.0' -o -name '*.hdf5' \) | grep -q .; then
  echo "refusing: data or secret-like files in app source"; find $OUT \( -name '*.parquet' -o -name '*secret*' \); exit 1
fi
echo "built $OUT ($(find $OUT -type f | wc -l | tr -d ' ') files, $(du -sh $OUT | cut -f1))"
