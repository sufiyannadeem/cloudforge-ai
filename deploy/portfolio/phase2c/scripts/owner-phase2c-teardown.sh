#!/usr/bin/env bash
set -euo pipefail

# Phase 2C Deployment-Owned Cleanup Script
# Rules:
# 1. Clean ONLY deployment-owned resources (Project=cf-portfolio / Terraform state).
# 2. Keep private operator t3.micro alive until K8s workloads, PVCs, ALBs, EFS, RDS and EKS are torn down.
# 3. Terminate owned standalone EC2s + operator SG before final VPC destroy (avoids ENI DependencyViolation).
# 4. Preserve Terraform state & state bucket until verified teardown + final credit check succeed.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
REGION="eu-west-1"
AUDIT_PROFILE="${AUDIT_PROFILE:-cloudforge-audit-keyless}"
DEPLOY_PROFILE="${DEPLOY_PROFILE:-cloudforge-deploy-keyless}"
TF_DEV="${ROOT}/infrastructure/terraform/environments/dev"
TF_VAR_DIR="${TF_VAR_DIR:?Set TF_VAR_DIR to owner-only directory holding backend.hcl and portfolio.tfvars}"

echo "=== STEP 1: Inspect Deployment-Owned Standalone EC2s (Tag Project=cf-portfolio, ManagedBy=phase2c-owner) ==="
OP_AND_TENANT_IDS="$(aws ec2 describe-instances --region "${REGION}" --profile "${AUDIT_PROFILE}" \
  --filters "Name=tag:Project,Values=cf-portfolio" "Name=tag:ManagedBy,Values=phase2c-owner" "Name=instance-state-name,Values=pending,running,stopping,stopped" \
  --query 'Reservations[].Instances[].InstanceId' --output text)"
echo "Owned standalone EC2s: ${OP_AND_TENANT_IDS:-none}"

echo "=== STEP 2: K8s Cleanup via Private Operator SSM (Operator Still Active) ==="
if [[ "${CONFIRM_K8S_CLEANED:-NO}" != "YES" ]]; then
  echo "Run via SSM on private operator t3.micro while operator access is active:"
  echo "  kubectl delete ingress,svc -A --field-selector metadata.namespace!=kube-system"
  echo "  kubectl delete pvc -A --all && kubectl delete applications -n argocd --all"
  echo "Verify zero LoadBalancers/EFS access points remain, then rerun with CONFIRM_K8S_CLEANED=YES."
  exit 2
fi

echo "=== STEP 3: Targeted Destroy of EKS, RDS, EFS, ALB, API Gateway, Endpoints (Operator Still Active) ==="
if [[ "${CONFIRM_STAGE1_DESTROY:-NO}" != "YES" ]]; then
  echo "Set CONFIRM_STAGE1_DESTROY=YES after confirming RDS deletion_protection/final_snapshot settings in ${TF_VAR_DIR}/portfolio.tfvars."
  exit 2
fi
terraform -chdir="${TF_DEV}" init -backend-config="${TF_VAR_DIR}/backend.hcl"
terraform -chdir="${TF_DEV}" destroy -var-file="${TF_VAR_DIR}/portfolio.tfvars" \
  -target=aws_apigatewayv2_api_mapping.public \
  -target=aws_apigatewayv2_domain_name.public \
  -target=aws_apigatewayv2_stage.default \
  -target=aws_apigatewayv2_api.main \
  -target=aws_apigatewayv2_vpc_link.main \
  -target=aws_autoscaling_attachment.frontend \
  -target=aws_lb_listener.internal_http \
  -target=aws_lb_target_group.frontend \
  -target=aws_lb.internal \
  -target=aws_eks_node_group.default \
  -target=aws_eks_addon.strict_vpc_cni \
  -target=aws_eks_cluster.main \
  -target=aws_db_instance.postgres \
  -target=aws_efs_mount_target.private \
  -target=aws_efs_file_system.workspaces \
  -target=aws_vpc_endpoint.runtime

echo "=== STEP 4: Terminate Deployment-Owned Standalone EC2s & Operator SG/Profile ==="
if [[ -n "${OP_AND_TENANT_IDS}" ]]; then
  aws ec2 terminate-instances --region "${REGION}" --profile "${DEPLOY_PROFILE}" --instance-ids ${OP_AND_TENANT_IDS}
  aws ec2 wait instance-terminated --region "${REGION}" --profile "${AUDIT_PROFILE}" --instance-ids ${OP_AND_TENANT_IDS}
fi
if [[ -n "${OPERATOR_SG_ID:-}" ]]; then
  aws ec2 delete-security-group --region "${REGION}" --profile "${DEPLOY_PROFILE}" --group-id "${OPERATOR_SG_ID}"
fi

echo "=== STEP 5: Final Terraform Destroy (Remaining VPC, NAT, EIP, KMS, Roles; State Preserved) ==="
terraform -chdir="${TF_DEV}" plan -destroy -var-file="${TF_VAR_DIR}/portfolio.tfvars" -out=destroy-final.tfplan
terraform -chdir="${TF_DEV}" apply destroy-final.tfplan
REMAINING="$(terraform -chdir="${TF_DEV}" state list | wc -l | tr -d ' ')"
if [[ "${REMAINING}" != "0" ]]; then
  echo "FATAL: ${REMAINING} Terraform-managed dev resources still in state. Preserving state bucket."
  exit 3
fi

echo "=== STEP 6: Verify Zero Remaining Regional Spend & >= $50.00 Reserve ==="
aws ec2 describe-instances --region "${REGION}" --profile "${AUDIT_PROFILE}" --filters "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[].Instances[].InstanceId'
aws ec2 describe-nat-gateways --region "${REGION}" --profile "${AUDIT_PROFILE}" --filter "Name=state,Values=pending,available" --query 'NatGateways[].NatGatewayId'
aws ec2 describe-addresses --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'Addresses[].AllocationId'
aws eks list-clusters --region "${REGION}" --profile "${AUDIT_PROFILE}"
aws rds describe-db-instances --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'DBInstances[].DBInstanceIdentifier'
aws elasticfilesystem describe-file-systems --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'FileSystems[].FileSystemId'
aws elbv2 describe-load-balancers --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'LoadBalancers[].LoadBalancerArn'
aws freetier get-account-plan-state --profile "${AUDIT_PROFILE}"

echo "Terraform state & bootstrap bucket preserved. Archive evidence and verify >= $50.00 reserve before any separate state/bootstrap cleanup."
