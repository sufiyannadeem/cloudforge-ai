# Dedicated database principals (Batch 28)

## Batch 12 production prerequisites

Supply the production RDS `FINOPS_PROJECT_DATABASE_URL` through the existing
secret configuration. It must use `cf_finops_project`, the certificate-matching
RDS DNS endpoint, and `sslmode=verify-full`. Mount the approved RDS CA bundle
at `/etc/cloudforge/db-ca/ca.crt` using `POSTGRES_CA_FILE`. Use the approved
immutable PostgreSQL registry reference for `POSTGRES_IMAGE` once available.
Final production rendering and connectivity require these inputs. Local DSNs,
CI database images, and retired release digests are unsuitable.

Batch 12 also needs a read-only AIOps server certificate and key with the
`aiops-service` DNS SAN, plus its trusted CA. Provide their paths as
`AIOPS_TLS_CERT_FILE`, `AIOPS_TLS_KEY_FILE`, and `AIOPS_TLS_CA_FILE` for
Compose. The Kubernetes preview requires the existing workload TLS runtime
and a separate Alertmanager client certificate for
`alertmanager.monitoring.svc.cluster.local`.

Production runtime now requires `cf_project`, `cf_infrastructure`, `cf_deployment`,
`cf_aiops`, `cf_finops_project`, `cf_finops_audit` and the scheduled worker
`cf_drift` respectively, and verified
TLS (`sslmode=verify-full`, actual DNS hostname and trusted CA). No shared-user or
plaintext fallback is accepted. Mount the real public CA at
`/etc/cloudforge/db-ca/ca.crt`; `PGSSLROOTCERT` or a DSN parameter selects it.
The server must reject non-TLS network connections and use SCRAM or approved
certificate authentication. Do not disable certificate verification for a proxy.

Runtime identities have no schema/DDL ownership. Production startup does not run
migrations. Development startup retains its previous migration behavior. The
explicit Go `server migrate` command and AIOps `python -m app.database` accept
`cf_migrator` with verified TLS in production, then exit without serving traffic.
Migration credentials must never be mounted in runtime pods.

For a **new or separately approved** dedicated database, a DBA executes
`001_principals.sql`, securely configures independent random credentials using
approved secret tooling, and then runs existing migrations in this order:

1. Project image with args `migrate` (001–006).
2. Infrastructure image with args `migrate`, `TERRAFORM_READ_ONLY=true` (001–013).
3. Deployment image with args `migrate` (001–006; no Kubernetes credentials needed).
4. AIOps image with command `python -m app.database`.
5. As migration owner, execute `002_runtime_grants.sql`; verify all 25 receipts.

These files are deployment bootstrap/grant instructions, not replacements for
historical migrations. No passwords are embedded; newly created login roles have
NULL passwords and cannot authenticate with a password until separately set.
Existing unsafe role attributes/memberships/runtime ownership cause failure.
Bootstrap also rejects runtime database/schema CREATE privileges and ownership
of databases, schemas or routines; table ACL cleanup cannot remove that authority.
Do not run ownership reassignment, revoke legacy access, rotate credentials or
restore an existing database automatically. Back up, inventory owners/grants,
review the handoff and drain services before a production transition. Retire the
old shared principal only after independent negative-grant and cutover checks.

Runtime ACLs are explicit, not blanket future grants. Table and column ACLs are
reset before applying the reviewed allowlist; migration-owned append functions
use a fixed search path and qualified objects, with no resource UPDATE grant to
the scheduled reader. Other services cannot read
account hashes/sessions or mutate users. Deployment can read approver public
identity and consume only the dispatch column of an AIOps approval; it cannot
forge approval fields. FinOps has project/resource metadata reads and a separate
SELECT/INSERT-only audit login. Apply/review a grant update after future migrations.
Compromise of the identity-owning project service remains a trust-root risk;
these grants do not constitute per-user database RLS or tamper-proof auditing.

The Kubernetes renderer uses four independent DB Secret references and a
required existing CA ConfigMap. Production Compose now requires independent DSNs
and the public CA path; its optional database still requires separately configured
server TLS. A client DSN alone does not configure the database server certificate.

Local proof (fresh labelled fixtures only):

```sh
python3 scripts/test-database-boundaries.py /tmp/cloudforge-db-boundaries-UNIQUE
```

This uses the reviewed cached PostgreSQL image, cached AIOps image, ephemeral
self-signed test CA, actual TLS connections, all one-shot migration commands,
role/grant denials and a real non-owner HTTP server. No live DB is targeted.
External CA/secret distribution, existing ownership handoff, grants under the
production DBA role, TLS proxy/RDS behavior and cutover remain BLOCKED until
separately approved and tested. The older recovery drill explicitly uses
**development** policy for its isolated non-TLS fixtures; it is not a production
TLS acceptance test.

## Batch 11.6 RDS IAM profile

After the principal, migrations and ACL audit, use DBA-only `006_rds_iam.sql` on
RDS PostgreSQL 16. It grants authentication membership with ADMIN/INHERIT/SET FALSE,
clears passwords and does not grant business privileges. Existing unrestricted
rds_iam memberships must be normalized by the DBA before re-running the strict
principal audits. Never mix IAM memberships with the password profile or put an
expiring token into a Secret/DSN. All IAM clients regenerate tokens at physical
connection time and require direct RDS DNS, verify-full and a reviewed CA.
Real RDS authentication/rotation with these membership options remains unverified.
See [security review](../../docs/BATCH_11_6_INFRASTRUCTURE_SECURITY.md).

## Execution lists

`bootstrap-manifest.json` is the reviewed execution list. `portable` scripts run on any
PostgreSQL 16 (including hosted CI); `rds_dba_only` scripts (`006_rds_iam.sql`) run only
by the RDS DBA and fail closed when the verified `rds_iam` role is absent. Never glob
`*.sql`; every new script must be classified in the manifest.
