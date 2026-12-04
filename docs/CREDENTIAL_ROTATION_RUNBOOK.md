> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Credential rotation runbook (owner actions)

No values appear here. Replacements are in `~/.cloudforge-rotation/rotation-20261128/` (dir 0700, files 0600, outside Git):
- `credentials.json`: 7 distinct Kubernetes Secrets from `scripts/generate-auth-secrets.py` (5 frontend↔service pairs, `cloudforge-aiops-deployment`, `cloudforge-frontend-credentials`/`CLOUDFORGE_SESSION_SECRET`).
- `additional.env`: `CLOUDFORGE_ALERTMANAGER_KEY`, `POSTGRES_PASSWORD`.

## Consumer inventory (variable → consumers; source: `docker-compose.yml`, `deploy/kubernetes/cloudforge-secrets-example.yml`)
| Variable | Consumers |
|---|---|
| `CLOUDFORGE_FRONTEND_{PROJECT,INFRASTRUCTURE,DEPLOYMENT,AIOPS,FINOPS}_KEY` | frontend (signer) + matching service as `CLOUDFORGE_FRONTEND_KEY` |
| `CLOUDFORGE_AIOPS_DEPLOYMENT_KEY` | aiops-service (signer), deployment-service (verifier) |
| `CLOUDFORGE_ALERTMANAGER_KEY` | aiops-service, alertmanager |
| `CLOUDFORGE_SESSION_SECRET` | frontend (CSRF HMAC) |
| `POSTGRES_PASSWORD` | postgres, project/infrastructure/deployment/aiops `DATABASE_URL` |
| `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` | infrastructure, deployment, aiops, finops containers; `~/.cloudforge-aws*` profiles |
| `CLOUDFORGE_INTERNAL_API_TOKEN` (legacy, GL-4) | no current consumer; revoke everywhere |
| `CLOUDFORGE_AUTH_PASSWORD`, `GRAFANA_SMTP_*`, `ALERTMANAGER_SMTP_*` | bootstrap login, Grafana, Alertmanager; reset at provider |

Environments: local compose (`.env`, `.env.backup-before-password-reset`), `docker-compose.prod.yml`, Kubernetes namespace `cloudforge`, CI/GitHub secrets, `~/.cloudforge-aws` and `~/.cloudforge-aws-container`.

## 1. Application secrets (apply with quiesce → replace → restart)
1. Stop frontend and services. 2. Apply the new values from `credentials.json` and `additional.env` to each environment's secret store (`kubectl apply -f` for Kubernetes; `.env` for compose). 3. Start verifiers first, then signers. 4. Remove the old values from every store, CI secret and shell history. 5. Delete `.env.backup-before-password-reset`.

## 2. Database password
After step 1 supplies the new value, run in the database as an admin: `ALTER ROLE cloudforge PASSWORD '<new>'` (paste interactively via `\password cloudforge` so it never reaches history or logs), then restart services with the matching `DATABASE_URL`. Confirm the old password fails with `psql` and the new succeeds.

## 3. AWS access key (owner console/CLI; not performed here)
1. IAM user: create a second access key. 2. Update `~/.cloudforge-aws*` and the `.env`/secret store. 3. Verify with `aws sts get-caller-identity` using the new key. 4. Set the old key inactive, check CloudTrail/last-used for 24h, then delete it. 5. Review CloudTrail for the old key's activity since first exposure. Prefer IRSA/role credentials over static keys.

## 4. Session invalidation
For every account, run the protected operator command `<project-service-binary> account revoke <username>` (increments `auth_users.session_version`). Changing `CLOUDFORGE_SESSION_SECRET` also invalidates CSRF tokens.

## 5. Legacy token revocation (GL-1…GL-4)
Remove `CLOUDFORGE_INTERNAL_API_TOKEN` and the historical test keys from all stores. Their literal values must not exist in any live Secret. After rotation, via the protected endpoints expect 401/403 for: the old bearer, a request signed with an old key, an old cookie and an old CSRF token; and 2xx for new ones.

## Local verification already done (no live systems touched)
Deployment Go tests pass; frontend service-identity test passes; aiops auth tests pass (34). The earlier Phase 3A tests show historical literals are rejected against distinct replacement verifier keys. Live old/new tests need the deployed endpoints.
