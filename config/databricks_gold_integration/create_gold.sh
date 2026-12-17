#!/bin/zsh
# Phase 4 Approval A: Gold tables. Creates: IAM role databricks-uc-ftir-gold-rw (qsd-ftir-gold only),
# UC credential ftir_gold_rw, external location ftir_gold, schema workspace.ftir_gold, 4 empty Delta tables.
# No processing, no Bronze/Silver access. Rollback: see reports/phase4_gold_approval_request.md (Approval A).
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_PROFILE=ftir-research AWS_REGION=us-east-1 DATABRICKS_CONFIG_PROFILE=HOUSE_OF_MINDS_FREE
D=config/databricks_gold_integration; R=databricks-uc-ftir-gold-rw; T=$(mktemp -d)
EXT=$(databricks storage-credentials create --json '{"name":"ftir_gold_rw","aws_iam_role":{"role_arn":"arn:aws:iam::877955776261:role/databricks-uc-ftir-gold-rw"},"read_only":false,"comment":"Read/write FTIR Gold bucket only. Phase 4 Approval A."}' --skip-validation -o json | python3 -c "import sys,json;print(json.load(sys.stdin)['aws_iam_role']['external_id'])")
echo "credential ftir_gold_rw created (external id obtained)"
sed "s/<EXTERNAL_ID_FROM_STORAGE_CREDENTIAL>/$EXT/" $D/iam_trust_policy.template.json > $D/iam_trust_policy.json
python3 -c "import json;d=json.load(open('$D/iam_trust_policy.json'));d['Statement'][0]['Principal']['AWS']=d['Statement'][0]['Principal']['AWS'][:1];json.dump(d,open('$T/boot.json','w'))"
aws iam create-role --role-name $R --assume-role-policy-document file://$T/boot.json --description "Unity Catalog read/write access to s3://qsd-ftir-gold only" --tags Key=project,Value=ftir-microplastics --query Role.Arn --output text
aws iam put-role-policy --role-name $R --policy-name ftir-gold-rw --policy-document file://$D/iam_permissions_policy.json
sleep 10; aws iam update-assume-role-policy --role-name $R --policy-document file://$D/iam_trust_policy.json
echo "IAM role ready; validating credential (retries for propagation)"
for i in 1 2 3 4 5 6; do sleep 10; databricks storage-credentials validate --json '{"storage_credential_name":"ftir_gold_rw","url":"s3://qsd-ftir-gold/","read_only":false}' -o json | python3 -c "import sys,json;r=json.load(sys.stdin)['results'];print(' ',{x['operation']:x['result'] for x in r});sys.exit(0 if all(x['result']=='PASS' for x in r if x['operation'] in ('READ','WRITE','DELETE','LIST')) else 1)" && break; done
databricks external-locations create ftir_gold s3://qsd-ftir-gold/ ftir_gold_rw --comment "FTIR Gold bucket (read/write). Phase 4 Approval A." --skip-validation -o json >/dev/null && echo "external location ftir_gold created"
databricks schemas create ftir_gold workspace --storage-root s3://qsd-ftir-gold/delta/ --comment "FTIR Gold: QC + preprocessed spectra (Phase 4). Inserts only; Bronze/Silver untouched." -o json >/dev/null && echo "schema workspace.ftir_gold created"
python3 - <<'PY'
import subprocess
for stmt in open("config/databricks_gold_integration/gold_tables.sql").read().split(";\n"):
    if stmt.strip():
        subprocess.run(["scripts/dbsql.sh", stmt.strip()], check=True)
print("4 Gold tables created")
PY
rm -rf $T; echo "APPROVAL A DONE"
