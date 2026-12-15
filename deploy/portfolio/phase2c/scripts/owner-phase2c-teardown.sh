#!/usr/bin/env bash
set -euo pipefail

# Phase 2C Deployment-Owned Cleanup & Interruption Rollback Script
# Rules:
# 1. Scope ONLY to unique DeploymentRun=${DEPLOYMENT_RUN_ID} + Project=cf-portfolio.
# 2. Keep private operator t3.micro alive until K8s workloads, PVCs, ALBs, EFS, RDS and EKS are torn down.
# 3. Terminate standalone DeploymentRun EC2s + operator SG/role BEFORE final VPC destroy.
# 4. Preserve Terraform state & state bucket until verified teardown & final credit audit pass.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
REGION="eu-west-1"
ACCOUNT_ID="933018172228"
AWS_BIN="${AWS_BIN:-aws}"
TF_BIN="${TF_BIN:-terraform}"
AUDIT_PROFILE="${AUDIT_PROFILE:-cloudforge-audit-keyless}"
CHANGE_PROFILE="${CHANGE_PROFILE:-cloudforge-change-keyless}"
CHANGE_ROLE_NAME="${CHANGE_ROLE_NAME:-cloudforge-human-change}"
DEPLOY_ROLE_NAME="${DEPLOY_ROLE_NAME:-cloudforge-deploy-keyless}"
TF_DEV="${ROOT}/infrastructure/terraform/environments/dev"
TF_VAR_DIR="${TF_VAR_DIR:?Set TF_VAR_DIR to owner-only directory holding backend.hcl and portfolio.tfvars}"
BOUNDARY_ARN="arn:aws:iam::${ACCOUNT_ID}:policy/CloudForgeDeployPermissionsBoundary"
# shellcheck source=./phase2c-auth-lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/phase2c-auth-lib.sh"

RUN_ID="${RUN_ID:-m12-4w-run1}"
DEPLOYMENT_RUN_ID="${DEPLOYMENT_RUN_ID:-cf-p2c-${RUN_ID}}"
if ! [[ "${DEPLOYMENT_RUN_ID}" =~ ^cf-p2c-[a-z0-9-]+$ ]]; then
  echo "FATAL: DEPLOYMENT_RUN_ID must match ^cf-p2c-[a-z0-9-]+$ (got '${DEPLOYMENT_RUN_ID}')"
  exit 2
fi
CLOCK_FILE="${CLOCK_FILE:-/tmp/cloudforge-phase2c-clock-${DEPLOYMENT_RUN_ID}.env}"
if [[ -f "${CLOCK_FILE}" ]]; then
  # shellcheck disable=SC1090
  source "${CLOCK_FILE}"
fi

echo "=== STEP 1: Inspect DeploymentRun-Owned Standalone EC2s (${DEPLOYMENT_RUN_ID}) ==="
OP_AND_TENANT_IDS="$("${AWS_BIN}" ec2 describe-instances --region "${REGION}" --profile "${AUDIT_PROFILE}" \
  --filters "Name=tag:Project,Values=cf-portfolio" "Name=tag:DeploymentRun,Values=${DEPLOYMENT_RUN_ID}" "Name=tag:ManagedBy,Values=phase2c-owner" "Name=instance-state-name,Values=pending,running,stopping,stopped" \
  --query 'Reservations[].Instances[].InstanceId' --output text)"
echo "Owned standalone EC2s: ${OP_AND_TENANT_IDS:-none}"

echo "=== STEP 2: K8s Cleanup via Private Operator SSM (Operator Still Active) ==="
if [[ "${CONFIRM_K8S_CLEANED:-NO}" != "YES" ]]; then
  echo "Run via SSM on private operator (${OPERATOR_INSTANCE_ID:-unknown}) while operator access is active:"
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
ensure_deploy_session --force
run_as_deploy "${TF_BIN}" -chdir="${TF_DEV}" init -backend-config="${TF_VAR_DIR}/backend.hcl" -lockfile=readonly
run_as_deploy "${TF_BIN}" -chdir="${TF_DEV}" destroy -auto-approve -var-file="${TF_VAR_DIR}/portfolio.tfvars" \
  -var="deployment_run_id=${DEPLOYMENT_RUN_ID}" -var="iam_permissions_boundary_arn=${BOUNDARY_ARN}" \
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

echo "=== STEP 4: Terminate DeploymentRun-Owned Standalone EC2s, Operator SG & IAM Profile/Role ==="
if [[ -n "${OP_AND_TENANT_IDS}" ]]; then
  run_as_deploy "${AWS_BIN}" ec2 terminate-instances --region "${REGION}" --instance-ids ${OP_AND_TENANT_IDS}
  "${AWS_BIN}" ec2 wait instance-terminated --region "${REGION}" --profile "${AUDIT_PROFILE}" --instance-ids ${OP_AND_TENANT_IDS}
fi
if [[ -n "${OPERATOR_SG_ID:-}" ]]; then
  run_as_deploy "${AWS_BIN}" ec2 delete-security-group --region "${REGION}" --group-id "${OPERATOR_SG_ID}"
fi
if [[ -n "${OPERATOR_PROFILE_NAME:-}" && -n "${OPERATOR_ROLE_NAME:-}" ]]; then
  run_as_deploy "${AWS_BIN}" iam remove-role-from-instance-profile --instance-profile-name "${OPERATOR_PROFILE_NAME}" --role-name "${OPERATOR_ROLE_NAME}"
  run_as_deploy "${AWS_BIN}" iam delete-instance-profile --instance-profile-name "${OPERATOR_PROFILE_NAME}"
  run_as_deploy "${AWS_BIN}" iam detach-role-policy --role-name "${OPERATOR_ROLE_NAME}" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
  run_as_deploy "${AWS_BIN}" iam delete-role --role-name "${OPERATOR_ROLE_NAME}"
fi

echo "=== STEP 5: Final Terraform Destroy (VPC, NAT, EIP, KMS, Workload Roles; State Preserved) ==="
run_as_deploy "${TF_BIN}" -chdir="${TF_DEV}" plan -destroy -var-file="${TF_VAR_DIR}/portfolio.tfvars" \
  -var="deployment_run_id=${DEPLOYMENT_RUN_ID}" -var="iam_permissions_boundary_arn=${BOUNDARY_ARN}" -out=destroy-final.tfplan
run_as_deploy "${TF_BIN}" -chdir="${TF_DEV}" apply -auto-approve destroy-final.tfplan
REMAINING="$(run_as_deploy "${TF_BIN}" -chdir="${TF_DEV}" state list | wc -l | tr -d ' ')"
if [[ "${REMAINING}" != "0" ]]; then
  echo "FATAL: ${REMAINING} Terraform-managed dev resources still in state. Preserving state bucket."
  exit 3
fi

echo "=== STEP 6: Verify Zero Remaining Regional Spend & >= \$50.00 Reserve ==="
"${AWS_BIN}" ec2 describe-instances --region "${REGION}" --profile "${AUDIT_PROFILE}" --filters "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[].Instances[].InstanceId'
"${AWS_BIN}" ec2 describe-nat-gateways --region "${REGION}" --profile "${AUDIT_PROFILE}" --filter "Name=state,Values=pending,available" --query 'NatGateways[].NatGatewayId'
"${AWS_BIN}" ec2 describe-addresses --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'Addresses[].AllocationId'
"${AWS_BIN}" eks list-clusters --region "${REGION}" --profile "${AUDIT_PROFILE}"
"${AWS_BIN}" rds describe-db-instances --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'DBInstances[].DBInstanceIdentifier'
"${AWS_BIN}" elasticfilesystem describe-file-systems --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'FileSystems[].FileSystemId'
"${AWS_BIN}" elbv2 describe-load-balancers --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'LoadBalancers[].LoadBalancerArn'
"${AWS_BIN}" freetier get-account-plan-state --profile "${AUDIT_PROFILE}"

echo "Terraform state & bootstrap bucket preserved. Archive audit evidence and verify >= \$50.00 reserve before any separate state/bootstrap cleanup."
