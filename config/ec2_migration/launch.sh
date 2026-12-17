#!/bin/zsh
# Phase 2: run the Drive -> S3 Bronze migration from a temporary EC2 instance in us-east-1.
# Review before running. Creates TEMPORARY resources; undo with ./cleanup.sh after the run.
#   - SSM SecureString /ftir/phase2/gdrive_token  (your Google read-only token; value never printed)
#   - IAM role + instance profile ftir-migration-ec2 (Bronze raw/ftir_samples read/write, NO delete)
#   - 1x m7i-flex.large (Free Tier eligible), 150 GB gp3, no SSH key, IMDSv2, self-terminates when done (5 h cap)
set -euo pipefail
cd "$(dirname "$0")/../.."
export AWS_PROFILE=ftir-research AWS_REGION=us-east-1
D=config/ec2_migration

aws s3 cp "${BUNDLE:?set BUNDLE=/path/to/bundle.tgz}" s3://qsd-ftir-scripts/phase2/bundle/bundle.tgz --sse AES256 --only-show-errors
echo "bundle uploaded"

aws ssm put-parameter --name /ftir/phase2/gdrive_token --type SecureString \
  --value file://config/secrets/gdrive_token.json --overwrite \
  --description "TEMP Google Drive readonly token for Phase 2 EC2 migration - delete after run" >/dev/null
echo "token stored as SecureString"

aws iam create-role --role-name ftir-migration-ec2 --assume-role-policy-document file://$D/ec2_role_trust.json \
  --description "TEMP: Phase 2 Drive->S3 Bronze migration instance role. Delete after run." \
  --tags Key=project,Value=ftir-microplastics Key=lifecycle,Value=temporary --query Role.Arn --output text
aws iam put-role-policy --role-name ftir-migration-ec2 --policy-name ftir-migration-least-privilege \
  --policy-document file://$D/ec2_role_policy.json
aws iam attach-role-policy --role-name ftir-migration-ec2 --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam create-instance-profile --instance-profile-name ftir-migration-ec2 >/dev/null
aws iam add-role-to-instance-profile --instance-profile-name ftir-migration-ec2 --role-name ftir-migration-ec2
echo "IAM role + instance profile ready; waiting for propagation..."
sleep 15

AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text)
IID=$(aws ec2 run-instances --image-id "$AMI" --instance-type m7i-flex.large --count 1 \
  --subnet-id subnet-0ad3219cb73e49553 \
  --iam-instance-profile Name=ftir-migration-ec2 \
  --instance-initiated-shutdown-behavior terminate \
  --metadata-options HttpTokens=required,HttpEndpoint=enabled \
  --block-device-mappings 'DeviceName=/dev/xvda,Ebs={VolumeSize=150,VolumeType=gp3,Encrypted=true,DeleteOnTermination=true}' \
  --user-data file://$D/user_data.sh \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=ftir-phase2-migration},{Key=project,Value=ftir-microplastics},{Key=lifecycle,Value=temporary}]' \
  --query 'Instances[0].InstanceId' --output text)
echo "LAUNCHED $IID"
echo "$IID" > $D/instance_id.txt
