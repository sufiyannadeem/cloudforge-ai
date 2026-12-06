# Local AWS isolation and production workload identity

Local Compose runs without AWS credentials. It does not mount developer AWS
configuration, static keys or human login caches. Terraform remains read-only,
Kubernetes deployment remains simulated by default, AIOps uses its mock provider,
and AWS billing calls are disabled. Local application, database and observability
features remain available. Real AWS APIs fail without a separately approved
workload identity; this local profile is not an AWS deployment configuration.

Production AWS deployment capability remains in the scoped IRSA service-account
roles, Terraform state/provisioner separation and per-service RDS IAM principals.
Use those reviewed roles with exact resource scopes and existing human approvals.
Do not grant application containers the human audit/change roles or administrator
credentials. Enabling live deployment requires its AWS, database, networking and
Kubernetes authorization prerequisites; credential cleanup does not authorize it.

Current database adapters enforce IRSA. EKS Pod Identity requires a separate
reviewed adapter, trust and networking migration. It is not a drop-in replacement.
Human CLI login caches must not be shared with containers or AI-agent processes.

`tests/test_local_aws_credential_isolation.py` renders synthetic Compose settings
without a Docker daemon or live credentials and verifies local isolation and
retention of scoped production IAM definitions. It does not validate a live AWS
deployment, production identity exchange or release authorization.
