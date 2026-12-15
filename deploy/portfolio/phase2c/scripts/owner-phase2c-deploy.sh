#!/usr/bin/env bash
set -euo pipefail

# Phase 2C Owner Execution Script (Fail-Closed, Gated Before Every Billable Stage)
# Usage: REVIEW-ONLY reference; owner supplies explicit APPROVE_GATE_<N>=YES per stage.
# Never stores secrets, never creates permanent IAM keys, never upgrades Free Plan.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
REGION="eu-west-1"
ACCOUNT_ID="933018172228"
AUDIT_PROFILE="${AUDIT_PROFILE:-cloudforge-audit-keyless}"
CHANGE_PROFILE="${CHANGE_PROFILE:-cloudforge-change-keyless}"
DEPLOY_ROLE_NAME="cloudforge-deploy-keyless"
DEPLOY_PROFILE="${DEPLOY_PROFILE:-cloudforge-deploy-keyless}"
BOUNDARY_NAME="CloudForgeDeployPermissionsBoundary"
STATE_BUCKET="cloudforge-ai-${ACCOUNT_ID}-tfstate"
STATE_LOG_BUCKET="cloudforge-ai-${ACCOUNT_ID}-state-logs"
ALB_LOG_BUCKET="cloudforge-ai-${ACCOUNT_ID}-alb-logs"
DOMAIN_NAME="cloudforge.nadeemsufiyan.in"
RUN_ID="${RUN_ID:-m12-4w-run1}"
CLOCK_FILE="${CLOCK_FILE:-/tmp/cloudforge-phase2c-clock-${RUN_ID}.env}"

require_gate() {
  local gate="$1" desc="$2"
  local var="APPROVE_${gate}"
  if [[ "${!var:-NO}" != "YES" ]]; then
    echo "[GATE BLOCKED] ${gate}: ${desc}"
    echo "Set ${var}=YES to explicitly authorize this step. Aborting with $0 new spend at this gate."
    exit 2
  fi
}

check_setup_clock_and_budget() {
  if [[ ! -f "${CLOCK_FILE}" ]]; then
    echo "FATAL: Cost clock not initialized (${CLOCK_FILE})."; exit 3
  fi
  # shellcheck disable=SC1090
  source "${CLOCK_FILE}"
  local now elapsed_h
  now="$(date -u +%s)"
  elapsed_h="$(python3 -c "print(round((${now} - ${T0_EPOCH}) / 3600.0, 2))")"
  python3 -c "
import json, runpy
plan = runpy.run_path('${ROOT}/scripts/portfolio-plan.py')
cfg = json.loads(open('${ROOT}/deploy/portfolio/cost-inputs.json').read())
res = plan['evaluate_timing_and_cost_guardrail'](cfg, setup_hours=6, healthy_hours=96, teardown_hours=6, elapsed_setup_hours=${elapsed_h}, actual_spent_credits_usd='${SPENT_USD:-0}')
print(json.dumps(res, indent=2))
if not res['preserves_50_reserve']:
    raise SystemExit(4)
" || { echo "[ABORT GUARDRAIL] Setup elapsed (${elapsed_h}h) or projected cost breached guardrail. Run owner-phase2c-teardown.sh immediately."; exit 4; }
}

echo "=== STAGE 0: Read-Only Preflight & Local Guardrails ($0.00) ==="
aws sts get-caller-identity --profile "${AUDIT_PROFILE}" --region "${REGION}"
aws freetier get-account-plan-state --profile "${AUDIT_PROFILE}"
aws eks describe-addon-versions --kubernetes-version 1.35 --addon-name vpc-cni --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'addons[0].addonVersions[0].addonVersion' --output text
python3 -c "
import json, pathlib
for p in sorted(pathlib.Path('${ROOT}/deploy/portfolio/phase2c/iam').glob('*.json')):
    raw = p.read_text(); json.loads(raw)
    nws = len(''.join(raw.split()))
    assert nws <= 6144, f'{p.name} exceeds 6144 non-ws chars: {nws}'
    print(p.name, 'non_ws=', nws)
"

require_gate "GATE_1_IAM_BOOTSTRAP" "Create ${BOUNDARY_NAME}, dedicated ${DEPLOY_ROLE_NAME}, and attach 03..05 policies (preserving audit/change roles)."
echo "=== GATE 1: Owner IAM Bootstrap ($0.00) ==="
TRUST_TMP="$(mktemp)"
trap 'rm -f "${TRUST_TMP}"' EXIT
aws iam get-role --role-name "${CHANGE_PROFILE}" --profile "${CHANGE_PROFILE}" --query 'Role.AssumeRolePolicyDocument' > "${TRUST_TMP}"
aws iam create-policy --policy-name "${BOUNDARY_NAME}" --policy-document "file://${ROOT}/deploy/portfolio/phase2c/iam/01-deploy-permissions-boundary.json" --profile "${CHANGE_PROFILE}" || true
aws iam create-role --role-name "${DEPLOY_ROLE_NAME}" --assume-role-policy-document "file://${TRUST_TMP}" --permissions-boundary "arn:aws:iam::${ACCOUNT_ID}:policy/${BOUNDARY_NAME}" --max-session-duration 3600 --profile "${CHANGE_PROFILE}" || true
for spec in \
  "CloudForgeDeployStateIamT3Micro:03-deploy-state-iam-and-t3micro.json" \
  "CloudForgeDeployNetworkEksCompute:04-deploy-network-eks-compute.json" \
  "CloudForgeDeployDataEdge:05-deploy-data-edge-fixed.json"; do
  pname="${spec%%:*}"; pfile="${spec#*:}"
  aws iam create-policy --policy-name "${pname}" --policy-document "file://${ROOT}/deploy/portfolio/phase2c/iam/${pfile}" --profile "${CHANGE_PROFILE}" || true
  aws iam attach-role-policy --role-name "${DEPLOY_ROLE_NAME}" --policy-arn "arn:aws:iam::${ACCOUNT_ID}:policy/${pname}" --profile "${CHANGE_PROFILE}"
done
echo "Verify dedicated deploy role works:"
aws sts get-caller-identity --profile "${DEPLOY_PROFILE}" --region "${REGION}"

require_gate "GATE_2_START_T0_BOOTSTRAP_STORAGE_KMS" "START COST CLOCK (T0): Create S3 log/state buckets & bootstrap KMS CMK (billable storage/KMS begins)."
echo "=== GATE 2: T0 Cost Clock Start & Bootstrap State/KMS ==="
T0_EPOCH="$(date -u +%s)"
T0_ISO="$(date -u -d "@${T0_EPOCH}" +%Y-%m-%dT%H:%M:%SZ)"
EXPIRES_ISO="$(date -u -d "@$((T0_EPOCH + 108*3600))" +%Y-%m-%dT%H:%M:%SZ)"
cat > "${CLOCK_FILE}" <<EOF
T0_EPOCH=${T0_EPOCH}
T0_ISO=${T0_ISO}
EXPIRES_ISO=${EXPIRES_ISO}
SPENT_USD=0.00
EOF
chmod 600 "${CLOCK_FILE}"
echo "Cost Clock T0=${T0_ISO}, Hard Teardown Deadline=${EXPIRES_ISO} (108h max)."

for bkt in "${STATE_LOG_BUCKET}" "${ALB_LOG_BUCKET}"; do
  aws s3api create-bucket --bucket "${bkt}" --region "${REGION}" --create-bucket-configuration LocationConstraint="${REGION}" --profile "${CHANGE_PROFILE}"
  aws s3api put-public-access-block --bucket "${bkt}" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true --profile "${CHANGE_PROFILE}"
  aws s3api put-bucket-encryption --bucket "${bkt}" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}' --profile "${CHANGE_PROFILE}"
done
terraform -chdir="${ROOT}/infrastructure/terraform/bootstrap" init
terraform -chdir="${ROOT}/infrastructure/terraform/bootstrap" plan \
  -var="account_id=${ACCOUNT_ID}" -var="aws_region=${REGION}" \
  -var="state_bucket_name=${STATE_BUCKET}" -var="state_access_log_bucket_name=${STATE_LOG_BUCKET}" \
  -var="runtime_principal_arn=arn:aws:iam::${ACCOUNT_ID}:role/cloudforge-local-workload" -out=bootstrap.tfplan
terraform -chdir="${ROOT}/infrastructure/terraform/bootstrap" apply bootstrap.tfplan

require_gate "GATE_3_ACM_CERT" "Request ACM certificate for ${DOMAIN_NAME} ($0) & complete GoDaddy DNS validation."
echo "=== GATE 3: ACM DNS Certificate ==="
CERT_ARN="$(aws acm request-certificate --domain-name "${DOMAIN_NAME}" --validation-method DNS --region "${REGION}" --profile "${CHANGE_PROFILE}" --query CertificateArn --output text)"
echo "CERT_ARN=${CERT_ARN} — add DNS CNAME record from describe-certificate to GoDaddy now, then wait until ISSUED."
aws acm wait certificate-validated --certificate-arn "${CERT_ARN}" --region "${REGION}" --profile "${AUDIT_PROFILE}"

require_gate "GATE_4_VPC_AND_T3MICRO_EC2" "Deploy VPC+NAT, operator SG/role, private operator t3.micro & tenant t3.micro (billable EC2+NAT begins)."
check_setup_clock_and_budget
echo "=== GATE 4: Staged VPC + Private Operator t3.micro + Tenant t3.micro ==="
# Expects owner-created private backend.hcl and base tfvars in /tmp/cf-phase2c-vars/ (chmod 700, never in Git)
TF_VAR_DIR="${TF_VAR_DIR:?Set TF_VAR_DIR to owner-only directory holding backend.hcl and portfolio.tfvars}"
terraform -chdir="${ROOT}/infrastructure/terraform/environments/dev" init -backend-config="${TF_VAR_DIR}/backend.hcl"
terraform -chdir="${ROOT}/infrastructure/terraform/environments/dev" apply -target=module.vpc -var-file="${TF_VAR_DIR}/portfolio.tfvars"
echo "Create operator SG (egress 443), cf-portfolio-operator-role (SSM only), launch private 1x t3.micro operator & 1x t3.micro tenant (Tag Project=cf-portfolio, standard credits, no public IP), update ${TF_VAR_DIR}/portfolio.tfvars with eks_operator_security_group_id, eks_operator_role_arn, portfolio_expires_at=${EXPIRES_ISO}."

require_gate "GATE_5_FULL_DEV_APPLY" "Plan & apply 4 x m7i-flex.large EKS, RDS db.t4g.small, EFS, ECR, Internal ALB, API Gateway v2."
check_setup_clock_and_budget
echo "=== GATE 5: Full Terraform Plan & Apply ==="
terraform -chdir="${ROOT}/infrastructure/terraform/environments/dev" plan -var-file="${TF_VAR_DIR}/portfolio.tfvars" -out=portfolio.tfplan
terraform -chdir="${ROOT}/infrastructure/terraform/environments/dev" apply portfolio.tfplan
terraform -chdir="${ROOT}/infrastructure/terraform/environments/dev" output godaddy_application_cname

require_gate "GATE_6_ACCEPTANCE" "Deploy preseeded secrets, migrations, ECR images & K8s manifests via SSM operator; verify acceptance within <= 6h setup."
check_setup_clock_and_budget
echo "=== GATE 6: Acceptance Complete -> Start >=96h Healthy Window ==="
T_ACCEPT_EPOCH="$(date -u +%s)"
echo "T_ACCEPT_EPOCH=${T_ACCEPT_EPOCH}" >> "${CLOCK_FILE}"
echo "96h healthy window ends at $(date -u -d "@$((T_ACCEPT_EPOCH + 96*3600))" +%Y-%m-%dT%H:%M:%SZ); MUST start teardown by min(T_accept+96h, T0+102h) = $(date -u -d "@$((T0_EPOCH + 102*3600))" +%Y-%m-%dT%H:%M:%SZ)."
