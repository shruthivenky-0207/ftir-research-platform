#!/bin/zsh
# Remove all temporary Phase 2 EC2-migration resources. Safe to re-run. Does NOT touch Bronze data.
set -uo pipefail
cd "$(dirname "$0")/../.."
export AWS_PROFILE=ftir-research AWS_REGION=us-east-1
D=config/ec2_migration
[ -f $D/instance_id.txt ] && aws ec2 terminate-instances --instance-ids "$(cat $D/instance_id.txt)" --query 'TerminatingInstances[].CurrentState.Name' --output text
aws ssm delete-parameter --name /ftir/phase2/gdrive_token && echo "token parameter deleted"
aws iam remove-role-from-instance-profile --instance-profile-name ftir-migration-ec2 --role-name ftir-migration-ec2
aws iam delete-instance-profile --instance-profile-name ftir-migration-ec2
aws iam detach-role-policy --role-name ftir-migration-ec2 --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam delete-role-policy --role-name ftir-migration-ec2 --policy-name ftir-migration-least-privilege
aws iam delete-role --role-name ftir-migration-ec2 && echo "IAM role deleted"
aws s3 rm s3://qsd-ftir-scripts/phase2/bundle/bundle.tgz --only-show-errors && echo "bundle deleted"
echo "cleanup done (run logs/report kept under s3://qsd-ftir-scripts/phase2/runs/)"
