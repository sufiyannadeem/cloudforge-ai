#!/usr/bin/env bash
# Shared fail-closed keyless STS session lifecycle for Phase 2C owner deploy/teardown.
# Never writes STS credentials to CLOCK_FILE, logs, or stdout.

_DEPLOY_AKID=""
_DEPLOY_SK=""
_DEPLOY_STOKEN=""
DEPLOY_SESSION_EXPIRES_EPOCH=0

verify_and_build_deploy_trust() {
  local out_trust="$1"
  local caller_arn
  caller_arn="$("${AWS_BIN}" sts get-caller-identity --profile "${CHANGE_PROFILE}" --region "${REGION}" --query 'Arn' --output text 2>/dev/null || true)"
  if [[ -n "${caller_arn}" && "${caller_arn}" != "None" ]]; then
    if ! [[ "${caller_arn}" =~ ^arn:aws:sts::${ACCOUNT_ID}:(assumed-role|federated-user)/ ]]; then
      echo "FATAL: CHANGE_PROFILE (${CHANGE_PROFILE}) must resolve to a keyless temporary session, got '${caller_arn}'" >&2
      exit 3
    fi
    if [[ "${caller_arn}" == *":assumed-role/"* && "${caller_arn}" != *":assumed-role/${CHANGE_ROLE_NAME}/"* ]]; then
      echo "FATAL: Unexpected caller role '${caller_arn}' (expected ${CHANGE_ROLE_NAME})" >&2
      exit 3
    fi
  fi

  local upstream_tmp
  upstream_tmp="$(mktemp)"
  "${AWS_BIN}" iam get-role --role-name "${CHANGE_ROLE_NAME}" --profile "${CHANGE_PROFILE}" --query 'Role.AssumeRolePolicyDocument' > "${upstream_tmp}"
  python3 - "${upstream_tmp}" "${out_trust}" "${ACCOUNT_ID}" "${CHANGE_ROLE_NAME}" <<'PY'
import json, sys

upstream_path, out_path, account_id, change_role = sys.argv[1:5]
upstream = json.loads(open(upstream_path, encoding="utf-8").read())
stmts = upstream.get("Statement", [])
if not stmts:
    raise SystemExit("Empty upstream trust policy on source role")

for s in stmts:
    if s.get("Effect") != "Allow":
        raise SystemExit(f"Unsupported upstream Effect: {s.get('Effect')}")
    pr = s.get("Principal")
    if pr == "*" or (isinstance(pr, dict) and "*" in str(pr)):
        raise SystemExit(f"Wildcard principal forbidden on {change_role}: {pr}")
    if not isinstance(pr, dict) or not any(k in pr for k in ("Federated", "AWS")):
        raise SystemExit(f"Unsupported upstream principal on {change_role}: {pr}")
    if "AWS" in pr:
        cond_s = json.dumps(s.get("Condition", {}))
        aws_prs = pr["AWS"] if isinstance(pr["AWS"], list) else [pr["AWS"]]
        if any(p.endswith(":root") or ":user/" in p for p in aws_prs) and "aws:MultiFactorAuthPresent" not in cond_s:
            raise SystemExit(f"Upstream root/user trust on {change_role} requires MFA condition")

# Build dedicated trust explicitly (do not blindly clone upstream Federated/MFA conditions onto role chaining).
deploy_trust = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "AllowVerifiedOwnerChangeRoleWithDeploymentRunTagSession",
            "Effect": "Allow",
            "Principal": {"AWS": f"arn:aws:iam::{account_id}:role/{change_role}"},
            "Action": ["sts:AssumeRole", "sts:TagSession"],
            "Condition": {
                "StringEquals": {
                    "aws:PrincipalAccount": account_id,
                    "aws:PrincipalArn": f"arn:aws:iam::{account_id}:role/{change_role}",
                },
                "BoolIfExists": {"aws:MultiFactorAuthPresent": "true"},
                "StringLike": {"aws:RequestTag/DeploymentRun": "cf-p2c-*"},
                "ForAllValues:StringEquals": {"aws:TagKeys": ["DeploymentRun"]},
            },
        }
    ],
}
open(out_path, "w", encoding="utf-8").write(json.dumps(deploy_trust))
print("Verified upstream change-role trust and built explicit deploy-role trust:", json.dumps(deploy_trust))
PY
  rm -f "${upstream_tmp}"
}

ensure_deploy_session() {
  local force="${1:-no}"
  local now
  now="${NOW_EPOCH_OVERRIDE:-$(date -u +%s)}"
  if [[ "${force}" != "--force" && "${DEPLOY_SESSION_EXPIRES_EPOCH:-0}" -gt 0 && $((now + 900)) -lt "${DEPLOY_SESSION_EXPIRES_EPOCH}" ]]; then
    return 0
  fi

  local role_arn="arn:aws:iam::${ACCOUNT_ID}:role/${DEPLOY_ROLE_NAME}"
  local creds_tsv rc=0
  set +e
  creds_tsv="$("${AWS_BIN}" sts assume-role \
    --role-arn "${role_arn}" \
    --role-session-name "${DEPLOYMENT_RUN_ID}" \
    --tags "Key=DeploymentRun,Value=${DEPLOYMENT_RUN_ID}" \
    --transitive-tag-keys DeploymentRun \
    --duration-seconds 3600 \
    --profile "${CHANGE_PROFILE}" --region "${REGION}" \
    --query 'Credentials.[AccessKeyId,SecretAccessKey,SessionToken,Expiration]' \
    --output text 2>/tmp/cloudforge-sts-err.log)"
  rc=$?
  set -e
  if [[ "${rc}" -ne 0 ]]; then
    echo "FATAL: Tagged sts:AssumeRole into ${DEPLOY_ROLE_NAME} (run=${DEPLOYMENT_RUN_ID}) failed." >&2
    echo "Verify ${CHANGE_PROFILE} browser/MFA session is active and ${CHANGE_ROLE_NAME} permits sts:AssumeRole + sts:TagSession on ${role_arn}." >&2
    sed 's/[A-Za-z0-9+/=]\{32,\}/[REDACTED]/g' /tmp/cloudforge-sts-err.log >&2 || true
    rm -f /tmp/cloudforge-sts-err.log
    exit 3
  fi
  rm -f /tmp/cloudforge-sts-err.log

  if [[ -n "${creds_tsv}" ]]; then
    local ak sk tok exp exp_epoch
    IFS=$'\t ' read -r ak sk tok exp <<< "${creds_tsv}"
    if [[ -z "${ak}" || -z "${sk}" || -z "${tok}" || -z "${exp}" ]]; then
      echo "FATAL: Malformed STS Credentials payload from assume-role" >&2
      exit 3
    fi
    exp_epoch="$(python3 -c 'import datetime, sys; print(int(datetime.datetime.fromisoformat(sys.argv[1].replace("Z","+00:00")).timestamp()))' "${exp}")"
    _DEPLOY_AKID="${ak}"
    _DEPLOY_SK="${sk}"
    _DEPLOY_STOKEN="${tok}"
    DEPLOY_SESSION_EXPIRES_EPOCH="${exp_epoch}"
    echo "Refreshed run-tagged STS session for ${DEPLOY_ROLE_NAME} (run=${DEPLOYMENT_RUN_ID}, expires=${exp})."
  else
    # Mocked CLI mode returns empty creds; track renewal timing only.
    DEPLOY_SESSION_EXPIRES_EPOCH=$((now + 3600))
  fi
}

run_as_deploy() {
  ensure_deploy_session
  if [[ -n "${_DEPLOY_AKID}" ]]; then
    env -u AWS_PROFILE \
      AWS_ACCESS_KEY_ID="${_DEPLOY_AKID}" \
      AWS_SECRET_ACCESS_KEY="${_DEPLOY_SK}" \
      AWS_SESSION_TOKEN="${_DEPLOY_STOKEN}" \
      AWS_REGION="${REGION}" \
      AWS_DEFAULT_REGION="${REGION}" \
      "$@"
  else
    "$@"
  fi
}
