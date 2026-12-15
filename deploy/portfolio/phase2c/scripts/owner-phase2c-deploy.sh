#!/usr/bin/env bash
set -euo pipefail

# Phase 2C Owner Execution Script (Fail-Closed, Gated, Resumable)
# Distinguishes CLI profiles (cloudforge-audit-keyless / cloudforge-change-keyless)
# from actual IAM roles (cloudforge-human-audit / cloudforge-human-change).
# Uses unique DeploymentRun ownership tag across all created resources.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
REGION="eu-west-1"
ACCOUNT_ID="933018172228"
AWS_BIN="${AWS_BIN:-aws}"
TF_BIN="${TF_BIN:-terraform}"

# CLI profiles vs IAM role names
AUDIT_PROFILE="${AUDIT_PROFILE:-cloudforge-audit-keyless}"
CHANGE_PROFILE="${CHANGE_PROFILE:-cloudforge-change-keyless}"
DEPLOY_PROFILE="${DEPLOY_PROFILE:-cloudforge-deploy-keyless}"
AUDIT_ROLE_NAME="${AUDIT_ROLE_NAME:-cloudforge-human-audit}"
CHANGE_ROLE_NAME="${CHANGE_ROLE_NAME:-cloudforge-human-change}"
DEPLOY_ROLE_NAME="${DEPLOY_ROLE_NAME:-cloudforge-deploy-keyless}"
BOUNDARY_NAME="CloudForgeDeployPermissionsBoundary"
BOUNDARY_ARN="arn:aws:iam::${ACCOUNT_ID}:policy/${BOUNDARY_NAME}"

STATE_BUCKET="cloudforge-ai-${ACCOUNT_ID}-tfstate"
STATE_LOG_BUCKET="cloudforge-ai-${ACCOUNT_ID}-state-logs"
ALB_LOG_BUCKET="cloudforge-ai-${ACCOUNT_ID}-alb-logs"
DOMAIN_NAME="cloudforge.nadeemsufiyan.in"
RUN_ID="${RUN_ID:-m12-4w-run1}"
DEPLOYMENT_RUN_ID="${DEPLOYMENT_RUN_ID:-cf-p2c-${RUN_ID}}"
if ! [[ "${DEPLOYMENT_RUN_ID}" =~ ^cf-p2c-[a-z0-9-]+$ ]]; then
  echo "FATAL: DEPLOYMENT_RUN_ID must match ^cf-p2c-[a-z0-9-]+$ (got '${DEPLOYMENT_RUN_ID}')"
  exit 2
fi
CLOCK_FILE="${CLOCK_FILE:-/tmp/cloudforge-phase2c-clock-${DEPLOYMENT_RUN_ID}.env}"

touch_clock_file() {
  if [[ ! -f "${CLOCK_FILE}" ]]; then
    : > "${CLOCK_FILE}"
    chmod 600 "${CLOCK_FILE}"
  fi
  # shellcheck disable=SC1090
  source "${CLOCK_FILE}"
}

save_kv() {
  local key="$1" val="$2"
  touch_clock_file
  python3 -c "
import pathlib
p = pathlib.Path('${CLOCK_FILE}')
lines = [l for l in p.read_text().splitlines() if l and not l.startswith('${key}=')]
lines.append('${key}=${val}')
p.write_text('\n'.join(lines) + '\n')
"
  # shellcheck disable=SC1090
  source "${CLOCK_FILE}"
}

require_gate() {
  local gate="$1" desc="$2"
  local var="APPROVE_${gate}"
  if [[ "${!var:-NO}" != "YES" ]]; then
    echo "[GATE BLOCKED] ${gate}: ${desc}"
    echo "Set ${var}=YES to explicitly authorize this step. Aborting with \$0 new spend at this gate."
    exit 2
  fi
}

check_setup_clock_and_budget() {
  touch_clock_file
  if [[ -z "${T0_EPOCH:-}" ]]; then
    echo "FATAL: Cost clock T0_EPOCH not initialized (${CLOCK_FILE})."; exit 3
  fi
  local now elapsed_h
  now="${NOW_EPOCH_OVERRIDE:-$(date -u +%s)}"
  elapsed_h="$(python3 -c "print(round(max(0.0, (${now} - ${T0_EPOCH}) / 3600.0), 4))")"
  python3 -c "
import json, runpy
plan = runpy.run_path('${ROOT}/scripts/portfolio-plan.py')
cfg = json.loads(open('${ROOT}/deploy/portfolio/cost-inputs.json').read())
res = plan['evaluate_timing_and_cost_guardrail'](
    cfg, setup_hours=6, healthy_hours=96, teardown_hours=6,
    elapsed_setup_hours=${elapsed_h}, actual_spent_credits_usd='${SPENT_USD:-0}'
)
print(json.dumps(res, indent=2))
if not res['preserves_50_reserve']:
    raise SystemExit(4)
" || { echo "[ABORT GUARDRAIL] Setup elapsed (${elapsed_h}h) or projected cost breached guardrail. Run owner-phase2c-teardown.sh."; exit 4; }
}

ensure_policy() {
  local pname="$1" pfile="$2"
  local parn="arn:aws:iam::${ACCOUNT_ID}:policy/${pname}"
  if "${AWS_BIN}" iam get-policy --policy-arn "${parn}" --profile "${CHANGE_PROFILE}" >/dev/null 2>&1; then
    echo "Policy ${pname} already exists (${parn})."
  else
    "${AWS_BIN}" iam create-policy --policy-name "${pname}" \
      --policy-document "file://${ROOT}/deploy/portfolio/phase2c/iam/${pfile}" \
      --tags Key=Project,Value=cf-portfolio Key=DeploymentRun,Value="${DEPLOYMENT_RUN_ID}" \
      --profile "${CHANGE_PROFILE}" >/dev/null
  fi
}

echo "=== STAGE 0: Read-Only Preflight & Local Guardrails (\$0.00, Run=${DEPLOYMENT_RUN_ID}) ==="
"${AWS_BIN}" sts get-caller-identity --profile "${AUDIT_PROFILE}" --region "${REGION}"
"${AWS_BIN}" freetier get-account-plan-state --profile "${AUDIT_PROFILE}"
"${AWS_BIN}" iam get-role --role-name "${AUDIT_ROLE_NAME}" --profile "${AUDIT_PROFILE}" --query 'Role.RoleName'
"${AWS_BIN}" iam get-role --role-name "${CHANGE_ROLE_NAME}" --profile "${AUDIT_PROFILE}" --query 'Role.RoleName'
"${AWS_BIN}" eks describe-addon-versions --kubernetes-version 1.35 --addon-name vpc-cni --region "${REGION}" --profile "${AUDIT_PROFILE}" --query 'addons[0].addonVersions[0].addonVersion' --output text
python3 -c "
import json, pathlib
for p in sorted(pathlib.Path('${ROOT}/deploy/portfolio/phase2c/iam').glob('*.json')):
    raw = p.read_text(); json.loads(raw)
    nws = len(''.join(raw.split()))
    assert '\"efs:' not in raw, f'Invalid efs: prefix in {p}'
    assert nws <= 6144, f'{p.name} exceeds 6144 non-ws chars: {nws}'
    print(p.name, 'non_ws=', nws)
"

touch_clock_file
if [[ "${GATE_1_DONE:-0}" != "1" ]]; then
  require_gate "GATE_1_IAM_BOOTSTRAP" "Create ${BOUNDARY_NAME} and dedicated ${DEPLOY_ROLE_NAME} (source trust from ${CHANGE_ROLE_NAME}; preserves ${AUDIT_ROLE_NAME}/${CHANGE_ROLE_NAME})."
  echo "=== GATE 1: Owner IAM Bootstrap & MFA Trust Verification (\$0.00) ==="
  TRUST_TMP="$(mktemp)"
  trap 'rm -f "${TRUST_TMP}"' EXIT
  "${AWS_BIN}" iam get-role --role-name "${CHANGE_ROLE_NAME}" --profile "${CHANGE_PROFILE}" --query 'Role.AssumeRolePolicyDocument' > "${TRUST_TMP}"
  python3 -c "
import json, sys
doc = json.loads(open('${TRUST_TMP}').read())
stmts = doc.get('Statement', [])
assert stmts, 'Empty trust policy'
for s in stmts:
    assert s.get('Effect') == 'Allow'
    pr = s.get('Principal')
    assert pr != '*' and not (isinstance(pr, dict) and '*' in str(pr)), f'Wildcard principal forbidden: {pr}'
    actions = s.get('Action', [])
    if isinstance(actions, str):
        actions = [actions]
    if 'sts:AssumeRole' in actions and 'sts:TagSession' not in actions:
        actions.append('sts:TagSession')
    s['Action'] = actions[0] if len(actions) == 1 else actions
    cond = s.get('Condition', {})
    # Require MFA condition or same-account verified federated provider
    has_mfa = 'aws:MultiFactorAuthPresent' in json.dumps(cond)
    has_fed = isinstance(pr, dict) and any(k in pr for k in ('Federated', 'AWS'))
    assert has_fed, f'Unsupported principal: {pr}'
    if not has_mfa and 'AWS' in pr:
        cond.setdefault('Bool', {})['aws:MultiFactorAuthPresent'] = 'true'
        cond.setdefault('StringEquals', {})['aws:PrincipalAccount'] = '${ACCOUNT_ID}'
    cond.setdefault('StringLike', {})['aws:RequestTag/DeploymentRun'] = 'cf-p2c-*'
    cond.setdefault('ForAllValues:StringEquals', {})['aws:TagKeys'] = ['DeploymentRun']
    s['Condition'] = cond
open('${TRUST_TMP}', 'w').write(json.dumps(doc))
print('Verified deploy role trust document:', json.dumps(doc))
"
  require_gate "OWNER_MFA_TRUST" "Confirm verified MFA/federated owner trust printed above for ${DEPLOY_ROLE_NAME}."
  ensure_policy "${BOUNDARY_NAME}" "01-deploy-permissions-boundary.json"
  if "${AWS_BIN}" iam get-role --role-name "${DEPLOY_ROLE_NAME}" --profile "${CHANGE_PROFILE}" >/dev/null 2>&1; then
    "${AWS_BIN}" iam update-assume-role-policy --role-name "${DEPLOY_ROLE_NAME}" --policy-document "file://${TRUST_TMP}" --profile "${CHANGE_PROFILE}"
    "${AWS_BIN}" iam put-role-permissions-boundary --role-name "${DEPLOY_ROLE_NAME}" --permissions-boundary "${BOUNDARY_ARN}" --profile "${CHANGE_PROFILE}"
  else
    "${AWS_BIN}" iam create-role --role-name "${DEPLOY_ROLE_NAME}" \
      --assume-role-policy-document "file://${TRUST_TMP}" \
      --permissions-boundary "${BOUNDARY_ARN}" --max-session-duration 3600 \
      --tags Key=Project,Value=cf-portfolio Key=DeploymentRun,Value="${DEPLOYMENT_RUN_ID}" \
      --profile "${CHANGE_PROFILE}" >/dev/null
  fi
  for spec in \
    "CloudForgeDeployStateIamT3Micro:03-deploy-state-iam-and-t3micro.json" \
    "CloudForgeDeployNetworkEksCompute:04-deploy-network-eks-compute.json" \
    "CloudForgeDeployDataEdge:05-deploy-data-edge-fixed.json"; do
    pname="${spec%%:*}"; pfile="${spec#*:}"
    ensure_policy "${pname}" "${pfile}"
    "${AWS_BIN}" iam attach-role-policy --role-name "${DEPLOY_ROLE_NAME}" --policy-arn "arn:aws:iam::${ACCOUNT_ID}:policy/${pname}" --profile "${CHANGE_PROFILE}"
  done
  "${AWS_BIN}" sts assume-role \
    --role-arn "arn:aws:iam::${ACCOUNT_ID}:role/${DEPLOY_ROLE_NAME}" \
    --role-session-name "${DEPLOYMENT_RUN_ID}" \
    --tags "Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}" \
    --transitive-tag-keys DeploymentRun \
    --duration-seconds 3600 \
    --profile "${CHANGE_PROFILE}" --region "${REGION}" --query 'AssumedRoleUser.Arn' --output text
  save_kv "GATE_1_DONE" "1"
else
  echo "=== GATE 1: Resuming past completed IAM bootstrap ==="
fi

if [[ "${GATE_2_DONE:-0}" != "1" ]]; then
  require_gate "GATE_2_START_T0_BOOTSTRAP_STORAGE_KMS" "START COST CLOCK (T0): Create S3 log/state buckets & bootstrap KMS CMK (first billable resource)."
  echo "=== GATE 2: T0 Cost Clock Start & Bootstrap State/KMS ==="
  if [[ -z "${T0_EPOCH:-}" ]]; then
    T0_EPOCH="$(date -u +%s)"
    T0_ISO="$(date -u -d "@${T0_EPOCH}" +%Y-%m-%dT%H:%M:%SZ)"
    EXPIRES_ISO="$(date -u -d "@$((T0_EPOCH + 108*3600))" +%Y-%m-%dT%H:%M:%SZ)"
    save_kv "T0_EPOCH" "${T0_EPOCH}"
    save_kv "T0_ISO" "${T0_ISO}"
    save_kv "EXPIRES_ISO" "${EXPIRES_ISO}"
    save_kv "SPENT_USD" "0.00"
  fi
  echo "Cost Clock T0=${T0_ISO}, Hard Teardown Deadline=${EXPIRES_ISO} (108h max)."
  for bkt in "${STATE_LOG_BUCKET}" "${ALB_LOG_BUCKET}"; do
    if ! "${AWS_BIN}" s3api head-bucket --bucket "${bkt}" --profile "${CHANGE_PROFILE}" >/dev/null 2>&1; then
      "${AWS_BIN}" s3api create-bucket --bucket "${bkt}" --region "${REGION}" --create-bucket-configuration LocationConstraint="${REGION}" --profile "${CHANGE_PROFILE}"
      "${AWS_BIN}" s3api put-public-access-block --bucket "${bkt}" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true --profile "${CHANGE_PROFILE}"
      "${AWS_BIN}" s3api put-bucket-encryption --bucket "${bkt}" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}' --profile "${CHANGE_PROFILE}"
      "${AWS_BIN}" s3api put-bucket-tagging --bucket "${bkt}" --tagging "TagSet=[{Key=Project,Value=cf-portfolio},{Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}}]" --profile "${CHANGE_PROFILE}"
    fi
  done
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/bootstrap" init -lockfile=readonly
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/bootstrap" plan \
    -var="account_id=${ACCOUNT_ID}" -var="aws_region=${REGION}" \
    -var="state_bucket_name=${STATE_BUCKET}" -var="state_access_log_bucket_name=${STATE_LOG_BUCKET}" \
    -var="runtime_principal_arn=arn:aws:iam::${ACCOUNT_ID}:role/cloudforge-local-workload" -out=bootstrap.tfplan
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/bootstrap" apply bootstrap.tfplan
  save_kv "GATE_2_DONE" "1"
else
  echo "=== GATE 2: Resuming past completed bootstrap (preserving T0=${T0_ISO:-unset}) ==="
fi

if [[ "${GATE_3_DONE:-0}" != "1" ]]; then
  require_gate "GATE_3_ACM_CERT" "Request ACM certificate for ${DOMAIN_NAME} (\$0) & complete GoDaddy DNS validation."
  check_setup_clock_and_budget
  echo "=== GATE 3: ACM DNS Certificate ==="
  if [[ -z "${CERT_ARN:-}" ]]; then
    CERT_ARN="$("${AWS_BIN}" acm request-certificate --domain-name "${DOMAIN_NAME}" --validation-method DNS \
      --tags Key=Project,Value=cf-portfolio Key=DeploymentRun,Value="${DEPLOYMENT_RUN_ID}" \
      --region "${REGION}" --profile "${CHANGE_PROFILE}" --query CertificateArn --output text)"
    save_kv "CERT_ARN" "${CERT_ARN}"
  fi
  echo "CERT_ARN=${CERT_ARN} — ensure DNS validation CNAME in GoDaddy, waiting for ISSUED..."
  "${AWS_BIN}" acm wait certificate-validated --certificate-arn "${CERT_ARN}" --region "${REGION}" --profile "${AUDIT_PROFILE}"
  save_kv "GATE_3_DONE" "1"
fi

TF_VAR_DIR="${TF_VAR_DIR:?Set TF_VAR_DIR to owner-only directory holding backend.hcl and portfolio.tfvars}"
if [[ "${GATE_4_DONE:-0}" != "1" ]]; then
  require_gate "GATE_4_VPC_AND_T3MICRO_EC2" "Deploy VPC+NAT, operator SG/role, private operator t3.micro & tenant t3.micro (Run=${DEPLOYMENT_RUN_ID})."
  check_setup_clock_and_budget
  echo "=== GATE 4: Staged VPC + Private Operator t3.micro + Tenant t3.micro ==="
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/environments/dev" init -backend-config="${TF_VAR_DIR}/backend.hcl" -lockfile=readonly
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/environments/dev" apply -target=module.vpc -var-file="${TF_VAR_DIR}/portfolio.tfvars"
  VPC_ID="$("${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/environments/dev" output -raw vpc_id)"
  PRIV_SUBNET_ID="$("${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/environments/dev" output -json private_subnets | python3 -c "import json,sys; print(json.load(sys.stdin)[0])")"
  AL2023_AMI="$("${AWS_BIN}" ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --region "${REGION}" --profile "${AUDIT_PROFILE}" --query Parameter.Value --output text)"
  save_kv "VPC_ID" "${VPC_ID}"
  save_kv "PRIV_SUBNET_ID" "${PRIV_SUBNET_ID}"

  OP_ROLE="cf-portfolio-op-role-${RUN_ID}"
  OP_PROF="cf-portfolio-op-prof-${RUN_ID}"
  if [[ -z "${OPERATOR_SG_ID:-}" ]]; then
    OPERATOR_SG_ID="$("${AWS_BIN}" ec2 create-security-group --group-name "cf-portfolio-op-sg-${RUN_ID}" \
      --description "Private EKS operator SG for ${DEPLOYMENT_RUN_ID}" --vpc-id "${VPC_ID}" \
      --tag-specifications "ResourceType=security-group,Tags=[{Key=Project,Value=cf-portfolio},{Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}},{Key=ManagedBy,Value=phase2c-owner}]" \
      --region "${REGION}" --profile "${DEPLOY_PROFILE}" --query GroupId --output text)"
    save_kv "OPERATOR_SG_ID" "${OPERATOR_SG_ID}"
  fi
  if ! "${AWS_BIN}" iam get-role --role-name "${OP_ROLE}" --profile "${DEPLOY_PROFILE}" >/dev/null 2>&1; then
    "${AWS_BIN}" iam create-role --role-name "${OP_ROLE}" \
      --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
      --permissions-boundary "${BOUNDARY_ARN}" \
      --tags Key=Project,Value=cf-portfolio Key=DeploymentRun,Value="${DEPLOYMENT_RUN_ID}" \
      --profile "${DEPLOY_PROFILE}" >/dev/null
    "${AWS_BIN}" iam attach-role-policy --role-name "${OP_ROLE}" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore --profile "${DEPLOY_PROFILE}"
    "${AWS_BIN}" iam create-instance-profile --instance-profile-name "${OP_PROF}" --profile "${DEPLOY_PROFILE}" >/dev/null
    "${AWS_BIN}" iam add-role-to-instance-profile --instance-profile-name "${OP_PROF}" --role-name "${OP_ROLE}" --profile "${DEPLOY_PROFILE}"
  fi
  save_kv "OPERATOR_ROLE_NAME" "${OP_ROLE}"
  save_kv "OPERATOR_PROFILE_NAME" "${OP_PROF}"

  if [[ -z "${OPERATOR_INSTANCE_ID:-}" ]]; then
    OPERATOR_INSTANCE_ID="$("${AWS_BIN}" ec2 run-instances --image-id "${AL2023_AMI}" --instance-type t3.micro \
      --subnet-id "${PRIV_SUBNET_ID}" --security-group-ids "${OPERATOR_SG_ID}" \
      --iam-instance-profile Name="${OP_PROF}" --no-associate-public-ip-address \
      --credit-specification CpuCredits=standard --metadata-options HttpTokens=required,HttpPutResponseHopLimit=1 \
      --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=cf-portfolio-operator-${RUN_ID}},{Key=Project,Value=cf-portfolio},{Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}},{Key=ManagedBy,Value=phase2c-owner},{Key=Role,Value=private-operator}]" \
      "ResourceType=volume,Tags=[{Key=Project,Value=cf-portfolio},{Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}}]" \
      --region "${REGION}" --profile "${DEPLOY_PROFILE}" --query 'Instances[0].InstanceId' --output text)"
    save_kv "OPERATOR_INSTANCE_ID" "${OPERATOR_INSTANCE_ID}"
  fi
  if [[ -z "${TENANT_INSTANCE_ID:-}" ]]; then
    TENANT_INSTANCE_ID="$("${AWS_BIN}" ec2 run-instances --image-id "${AL2023_AMI}" --instance-type t3.micro \
      --subnet-id "${PRIV_SUBNET_ID}" --security-group-ids "${OPERATOR_SG_ID}" \
      --no-associate-public-ip-address --credit-specification CpuCredits=standard \
      --metadata-options HttpTokens=required,HttpPutResponseHopLimit=1 \
      --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=cf-portfolio-tenant-${RUN_ID}},{Key=Project,Value=cf-portfolio},{Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}},{Key=ManagedBy,Value=phase2c-owner},{Key=Role,Value=tenant}]" \
      "ResourceType=volume,Tags=[{Key=Project,Value=cf-portfolio},{Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}}]" \
      --region "${REGION}" --profile "${DEPLOY_PROFILE}" --query 'Instances[0].InstanceId' --output text)"
    save_kv "TENANT_INSTANCE_ID" "${TENANT_INSTANCE_ID}"
  fi
  echo "Operator EC2=${OPERATOR_INSTANCE_ID}, Tenant EC2=${TENANT_INSTANCE_ID}, Operator SG=${OPERATOR_SG_ID}, Role=arn:aws:iam::${ACCOUNT_ID}:role/${OP_ROLE}"
  save_kv "GATE_4_DONE" "1"
fi

if [[ "${GATE_5_DONE:-0}" != "1" ]]; then
  require_gate "GATE_5_FULL_DEV_APPLY" "Plan & apply 4 x m7i-flex.large EKS, RDS db.t4g.small, EFS, ECR, Internal ALB, API Gateway v2."
  check_setup_clock_and_budget
  echo "=== GATE 5: Full Terraform Plan & Apply ==="
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/environments/dev" plan -var-file="${TF_VAR_DIR}/portfolio.tfvars" -out=portfolio.tfplan
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/environments/dev" apply portfolio.tfplan
  "${TF_BIN}" -chdir="${ROOT}/infrastructure/terraform/environments/dev" output godaddy_application_cname
  save_kv "GATE_5_DONE" "1"
fi

if [[ "${GATE_6_DONE:-0}" != "1" ]]; then
  require_gate "GATE_6_ACCEPTANCE" "Confirm secrets, migrations, ECR images & K8s acceptance passed within <= 6h setup; starts >= 96h healthy window."
  check_setup_clock_and_budget
  T_ACCEPT_EPOCH="${NOW_EPOCH_OVERRIDE:-$(date -u +%s)}"
  save_kv "T_ACCEPT_EPOCH" "${T_ACCEPT_EPOCH}"
  save_kv "GATE_6_DONE" "1"
  echo "Acceptance recorded at T_ACCEPT_EPOCH=${T_ACCEPT_EPOCH}; MUST begin teardown by min(T_accept+96h, T0+102h) = $(date -u -d "@$((T0_EPOCH + 102*3600))" +%Y-%m-%dT%H:%M:%SZ)."
fi
