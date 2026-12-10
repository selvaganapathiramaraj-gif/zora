#!/bin/bash
# Create the ZORA server on AWS: key pair, firewall (security group), Ubuntu 24.04 server,
# fixed IP (Elastic IP) and a monthly budget alarm. Run it in AWS CloudShell (it uses the
# signed-in account), not on a laptop with other AWS credentials.
#
#   MY_IP=1.2.3.4 ALERT_EMAIL=you@example.com bash aws-create-server.sh
#
# MY_IP is your computer's public IP (on the Mac: curl -s https://checkip.amazonaws.com);
# only it may use SSH. Defaults: Mumbai, m7i-flex.large (x86, 8 GB, free-plan eligible),
# 40 GB gp3 disk, $20 budget. Override with REGION, INSTANCE_TYPE, ARCH (amd64 or arm64,
# matching the type: m7g.* needs arm64), DISK_GB, BUDGET_USD.
#
# It stops if a resource with the same name already exists, so it never creates a second
# server by accident. Download the key file it writes (zora-key.pem) from CloudShell with
# Actions -> Download file, and keep it: it is the only way to log in over SSH.
set -euo pipefail

MY_IP="${MY_IP:?set MY_IP to the public IP of your computer (curl -s https://checkip.amazonaws.com)}"
ALERT_EMAIL="${ALERT_EMAIL:?set ALERT_EMAIL for the budget alarm}"
export AWS_DEFAULT_REGION="${REGION:-ap-south-1}"
INSTANCE_TYPE="${INSTANCE_TYPE:-m7i-flex.large}"
ARCH="${ARCH:-amd64}"
DISK_GB="${DISK_GB:-40}"
BUDGET_USD="${BUDGET_USD:-20}"
NAME=zora-server
KEY=zora-key
GROUP=zora-web

echo "Region $AWS_DEFAULT_REGION, $INSTANCE_TYPE ($ARCH), ${DISK_GB} GB, SSH from $MY_IP only"

# 1. Nothing of ours exists yet.
if aws ec2 describe-key-pairs --key-names "$KEY" >/dev/null 2>&1; then
  echo "key pair $KEY already exists; stopping so nothing is created twice" >&2; exit 1
fi
if [ "$(aws ec2 describe-instances --filters "Name=tag:Name,Values=$NAME" \
      "Name=instance-state-name,Values=pending,running,stopping,stopped" \
      --query 'length(Reservations[].Instances[])' --output text)" != "0" ]; then
  echo "an instance named $NAME already exists; stopping" >&2; exit 1
fi

# 2. Latest Ubuntu 24.04 image, published by Canonical.
AMI=$(aws ssm get-parameter \
  --name "/aws/service/canonical/ubuntu/server/24.04/stable/current/$ARCH/hvm/ebs-gp3/ami-id" \
  --query Parameter.Value --output text)
echo "Ubuntu 24.04 image: $AMI"

# 3. Key pair: the private key is written here once and never shown again.
aws ec2 create-key-pair --key-name "$KEY" --key-type ed25519 \
  --query KeyMaterial --output text > "$KEY.pem"
chmod 400 "$KEY.pem"
echo "key saved to $(pwd)/$KEY.pem: download it now (Actions -> Download file)"

# 4. Firewall: SSH from your IP only; web from anywhere. Database, app and model ports stay closed.
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
SG=$(aws ec2 create-security-group --group-name "$GROUP" --vpc-id "$VPC" \
  --description "ZORA: SSH from owner, HTTP and HTTPS from anywhere" --query GroupId --output text)
aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port 22 --cidr "$MY_IP/32" >/dev/null
for port in 80 443; do
  aws ec2 authorize-security-group-ingress --group-id "$SG" --protocol tcp --port "$port" --cidr 0.0.0.0/0 >/dev/null
done
echo "security group $GROUP ($SG): 22 from $MY_IP, 80 and 443 open"

# 5. The server. IMDSv2 only; the disk is deleted with the server only if you terminate it.
ID=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$INSTANCE_TYPE" \
  --key-name "$KEY" --security-group-ids "$SG" \
  --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=$DISK_GB,VolumeType=gp3}" \
  --metadata-options HttpTokens=required \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]" \
  --query 'Instances[0].InstanceId' --output text)
echo "starting $ID ..."
aws ec2 wait instance-running --instance-ids "$ID"

# 6. Fixed public IP.
ALLOC=$(aws ec2 allocate-address --domain vpc \
  --tag-specifications "ResourceType=elastic-ip,Tags=[{Key=Name,Value=$NAME}]" \
  --query AllocationId --output text)
aws ec2 associate-address --instance-id "$ID" --allocation-id "$ALLOC" >/dev/null
IP=$(aws ec2 describe-addresses --allocation-ids "$ALLOC" --query 'Addresses[0].PublicIp' --output text)

# 7. Monthly budget alarm: email at 80% of the amount (actual) and 100% (forecast).
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
if aws budgets describe-budget --account-id "$ACCOUNT" --budget-name zora-monthly >/dev/null 2>&1; then
  echo "budget zora-monthly already exists; left as it is"
else
  aws budgets create-budget --account-id "$ACCOUNT" \
    --budget "{\"BudgetName\":\"zora-monthly\",\"BudgetLimit\":{\"Amount\":\"$BUDGET_USD\",\"Unit\":\"USD\"},\"TimeUnit\":\"MONTHLY\",\"BudgetType\":\"COST\"}" \
    --notifications-with-subscribers \
      "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":80,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$ALERT_EMAIL\"}]},
        {\"Notification\":{\"NotificationType\":\"FORECASTED\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":100,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$ALERT_EMAIL\"}]}]"
  echo "budget alarm: \$$BUDGET_USD a month, emails to $ALERT_EMAIL"
fi

cat <<DONE

Done.
  Server:     $NAME ($ID), $INSTANCE_TYPE in $AWS_DEFAULT_REGION
  Fixed IP:   $IP
  Log in from your Mac (after downloading $KEY.pem to ~/.ssh/):
    chmod 400 ~/.ssh/$KEY.pem
    ssh -i ~/.ssh/$KEY.pem ubuntu@$IP
  Then continue with docs/deployment.md, step 2 (DuckDNS name for $IP).
  To pause costs: EC2 -> Instances -> $NAME -> Instance state -> Stop (not Terminate).
DONE
