#!/bin/zsh
# Gold storage access ONLY (no tables, no compute). Creates:
#   UC storage credential ftir_gold_rw  ->  IAM role databricks-uc-ftir-gold-rw (s3://qsd-ftir-gold only)
#   UC external location ftir_gold (s3://qsd-ftir-gold/), schema workspace.ftir_gold (s3://qsd-ftir-gold/delta/)
# Same pattern as the working Silver role. Gold tables are created later by the Gold job.
# Rollback (reverse order): databricks schemas delete workspace.ftir_gold; databricks external-locations delete ftir_gold;
#   databricks storage-credentials delete ftir_gold_rw; aws iam delete-role-policy --role-name databricks-uc-ftir-gold-rw
#   --policy-name ftir-gold-rw; aws iam delete-role --role-name databricks-uc-ftir-gold-rw
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_PROFILE=ftir-research AWS_REGION=us-east-1 DATABRICKS_CONFIG_PROFILE=HOUSE_OF_MINDS_FREE
D=config/databricks_gold_integration; R=databricks-uc-ftir-gold-rw; T=$(mktemp -d)
EXT=$(databricks storage-credentials create --json '{"name":"ftir_gold_rw","aws_iam_role":{"role_arn":"arn:aws:iam::877955776261:role/databricks-uc-ftir-gold-rw"},"read_only":false,"comment":"Read/write FTIR Gold bucket only."}' --skip-validation -o json | python3 -c "import sys,json;print(json.load(sys.stdin)['aws_iam_role']['external_id'])")
echo "1/5 credential ftir_gold_rw created"
sed "s/<EXTERNAL_ID_FROM_STORAGE_CREDENTIAL>/$EXT/" $D/iam_trust_policy.template.json > $D/iam_trust_policy.json
python3 -c "import json;d=json.load(open('$D/iam_trust_policy.json'));d['Statement'][0]['Principal']['AWS']=d['Statement'][0]['Principal']['AWS'][:1];json.dump(d,open('$T/boot.json','w'))"
aws iam create-role --role-name $R --assume-role-policy-document file://$T/boot.json --description "Unity Catalog read/write access to s3://qsd-ftir-gold only" --tags Key=project,Value=ftir-microplastics --query Role.Arn --output text
aws iam put-role-policy --role-name $R --policy-name ftir-gold-rw --policy-document file://$D/iam_permissions_policy.json
sleep 10; aws iam update-assume-role-policy --role-name $R --policy-document file://$D/iam_trust_policy.json
echo "2/5 IAM role created (Gold bucket only)"
ok=0; for i in 1 2 3 4 5 6 7 8; do sleep 10; if databricks storage-credentials validate --json '{"storage_credential_name":"ftir_gold_rw","url":"s3://qsd-ftir-gold/","read_only":false}' -o json | python3 -c "import sys,json;r=json.load(sys.stdin)['results'];print('  ',{x.get('operation','other'):x['result'] for x in r});sys.exit(0 if all(x['result']=='PASS' for x in r if x.get('operation') in ('READ','WRITE','DELETE','LIST')) else 1)"; then ok=1; break; fi; done
[ $ok = 1 ] || { echo "credential validation did not pass yet - rerun the validate step"; exit 1; }
echo "3/5 credential validated"
databricks external-locations create ftir_gold s3://qsd-ftir-gold/ ftir_gold_rw --comment "FTIR Gold bucket (read/write)." -o json >/dev/null && echo "4/5 external location ftir_gold created"
databricks schemas create ftir_gold workspace --storage-root s3://qsd-ftir-gold/delta/ --comment "FTIR Gold: dashboard tables (Gavin rules + Silver v2 quality)." -o json >/dev/null && echo "5/5 schema workspace.ftir_gold created"
rm -rf $T; echo "GOLD ACCESS READY"
