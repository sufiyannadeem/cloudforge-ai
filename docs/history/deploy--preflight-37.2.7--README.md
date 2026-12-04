> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.7 — preview capacity safety

**Recommended conditional configuration: two fixed m6a.large workers**, one EFS
CSI controller, two replicas of all six services, no-surge serialized app updates,
cold/maintenance migrations. **Deployment remains NO-GO.** This removes the T-family
credit failure mode, but does not turn 150m scheduling headroom into proven safety.
No AWS reads/mutations, account upgrades, image publication, workflow dispatch or
Git writes were performed. Prior account/catalog evidence is reused unchanged.

## CPU and failure review

Requests consume **3710m / 3860m allocatable CPU (96.11%)**, with 7336Mi memory and
32 pods. Memory budget remains conservative 6627Mi/node. The example placement is
1910m/3904Mi and 1800m/3432Mi, leaving only 20m and 130m CPU respectively. It is an
existence proof, not guaranteed singleton placement. Reserving even **100m extra
per node** fails the declared budget. This sensitivity is not a Kubernetes rule
or a measured overhead requirement. No requests/security/components were reduced.

T3a.large and T3.large both earn 36 credits/hour/node, baseline 30% per vCPU:
**1.2 sustained vCPU total**, versus 3.71 requested. At actual sustained 3.71vCPU,
net pair credit burn would be 150.6/hour. Even a full, balanced 1728-credit bank
lasts only 11.47h; individual nodes can exhaust earlier. Fresh T3/T3a instances have
no launch credits. Standard mode throttles instead of charging surplus; Unlimited
remains prohibited. Requests are not measured use, so low preview traffic might
stay below baseline, but no evidence establishes that. Intel T3.large costs more
without improving this limit. M6a.large removes CPU credits, retaining the same
2-vCPU/8GiB shape; it cannot fix request fragmentation or add spare capacity.
[Official credit behavior](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-credits-baseline-concepts.html),
[instance specifications](https://docs.aws.amazon.com/ec2/latest/instancetypes/gp.html).

| Phase / failure | Offline finding and mandatory response |
|---|---|
| Cold startup | Final requests fit; cold image pulls, TLS/SQLite/TSDB startup and CPU peaks unmeasured. Start monitoring first, then services one at a time; wait for two Ready replicas and stable pressure before advancing. Do not run migrations concurrently. |
| Steady preview | Declared fit only. No spare auxiliary pod admission; measure actual per-node utilization, throttling, RSS, disk, latency and Pending/OOM events. Unknown headroom is a blocker. |
| Ordered migration with apps stopped | 2310m/5288Mi, 21 pods fits. Use existing dedicated migration identity, single ordered job and persisted receipts. Failure blocks apps; do not bypass grants/receipts or blindly rerun partial DDL. |
| Migration beside running apps | 3910m/7592Mi, CPU FAIL. Stop apps and quiesce operations; maintenance only. |
| Serialized update | maxSurge0/maxUnavailable1; one service at a time. Terminating pods can retain resources and leave replacements Pending. Wait for old termination and both replicas Ready before the next service. |
| Failed update/readiness | Stop progression. Roll back only that Deployment at no surge after resource release, with operations quiesced; retain approvals, leases, fencing and infrastructure PDB. No force deletion/eviction or request reductions. Health/API timeout is not permission to start another job. |
| Node/zone loss | Cannot restore the full 3710m budget on one 1930m node. Hostname/zone minDomains2 and RWO AZ binding can block replacements. Degraded service/recovery downtime is expected; no HA or automatic scale-out promise. |
| EFS controller loss | Existing filesystem/database durability is unchanged, but dynamic provisioning/reconciliation loses redundancy. Wait for controller recovery; retain both EFS node agents and both EBS controllers. |
| Monitoring restart/PVC failure | Singleton Recreate avoids surge/RWO multi-attach. Monitoring is temporarily blind; stop updates/intake and use operator observation. Do not delete PVCs or change AZ bindings to force recovery. |

The launch template now emits Standard credit settings only for burstable pools;
nonburstable pools omit the unsupported setting. Empty/mixed-credit pools fail a
precondition. Existing default t3.medium behavior, IMDSv2/hop1, encrypted 20Gi gp3
roots, private networking and fixed preview pool are preserved. No full architecture
change. `free-plan.tfvars.example` is an alternative preview file, not an extra
conflicting override. Reuse the 37.2.6 deployment binding/no-surge mode and single
EFS controller configuration; do not accidentally restore the 37.2.5 EFS pair.

## Monitoring integration completed offline

`scripts/render-preview-monitoring.py` renders **four pinned, single-container
workloads**, ClusterIP Services, 16+2+2Gi RWO PVCs, ConfigMaps, namespace-scoped
read-only KSM RBAC and default-deny network policies. CPU/RAM requests are exactly
the existing 450m/1024Mi budget; no extra sidecars/init containers or AWS services.
Memory limits (Prometheus1Gi, Grafana512Mi, Alertmanager/KSM256Mi) are guardrails,
not measured sizing acceptance. PVC class must be supplied and independently
verified encrypted gp3/WaitForFirstConsumer; the renderer does not create it.

- Prometheus, Grafana, Alertmanager and KSM use native server TLS >=1.2 and distinct
  preseeded TLS Secrets; trusted CA comes from a required ConfigMap. No invented
  certificate/key/account/endpoint values. Unbound template exits2, not a manifest.
- Prometheus scrapes its server, Alertmanager and KSM over CA-verified HTTPS;
  alert delivery to Alertmanager is also HTTPS, with no insecure verification
  override. Grafana's internal datasource uses HTTPS/default Go CA verification
  and mounted SSL_CERT_FILE; anonymous login/signup are disabled and admin
  credentials are required preseeded Secret references. Leaf watching is enabled.
- The existing deployment-service metrics and authenticated AIOps webhook paths
  retain their existing private HTTP transport, isolated to the exact namespace,
  app and port peers. No claim of new TLS on application listeners is made.
  A headless metrics Service/DNS A discovery scrapes both ready deployment replicas
  rather than randomly scraping one load-balanced Service endpoint. No Prometheus
  API token or Kubernetes discovery privilege is needed.
- Existing recording/SLO/availability rules and Grafana dashboard are mounted;
  preview-disabled drift rules are excluded. Prometheus retention is capped at
  five days/12GB of blocks on16Gi, scrape30s/sample limits10000, query concurrency2
  and max samples1m. WAL/head/cardinality can still fill memory/disk; limits are
  not a performance guarantee. No remote write, SMTP or public dashboard enabled.
- Only KSM receives a Kubernetes token. Its Role lists/watches the four reviewed
  workload resources in cloudforge; no Secrets, cluster-wide RBAC or AWS IAM role.
  API CIDRs must be bound private ranges; public/open CIDRs are rejected.
- Network policies precede workload creation (also sync-wave -20). Other inputs,
  RBAC/PVCs/config precede workloads. No new public ingress or egress allowance.
  KSM telemetry is TLS on8081 for kubelet /readyz, without a Service or pod-policy
  ingress allowance; metrics Service exposes8080 only. Native probe paths match
  pinned source. HTTPS kubelet probes do not verify certificates; TCP startup
  probes are not TLS acceptance. Verify actual CA/SAN/hostname/expiry with real
  clients separately; live probes/CNI node-origin behavior must pass.

Official pinned configuration references:
[Prometheus3.5 TLS](https://raw.githubusercontent.com/prometheus/prometheus/v3.5.0/docs/configuration/https.md),
[Prometheus3.5 config](https://raw.githubusercontent.com/prometheus/prometheus/v3.5.0/docs/configuration/configuration.md),
[Grafana12.1.1 settings](https://raw.githubusercontent.com/grafana/grafana/v12.1.1/conf/defaults.ini),
[KSM2.20 TLS/probes](https://raw.githubusercontent.com/kubernetes/kube-state-metrics/v2.20.0/pkg/app/server.go),
[Alertmanager0.28.1 native listener](https://raw.githubusercontent.com/prometheus/alertmanager/v0.28.1/cmd/alertmanager/main.go).

Before any future authorized deployment, bind `monitoring-bindings.template.json`:
existing monitoring namespace; real encrypted storage class; private API CIDRs;
CA ConfigMap with ca.crt in **both monitoring and cloudforge**; four TLS Secrets
with tls.crt/tls.key and service SANs `NAME.monitoring.svc` (and cluster.local if
used); nonexpired chains valid for the full run/cleanup; Grafana admin credentials;
monitoring copy of the exact AIOps alertmanager identity key. Verify chains/key
matches offline once supplied. Secret-key declarations alone are not proof of
existence/content. No secret values are rendered/logged. Restart clients safely
if rotating a CA; never disable verification to work around expiry/trust failures.

Only then render locally with `--config PATH` for review. Do not apply generated
fixtures. Preseed isolation/configuration; allow WaitForFirstConsumer PVCs to bind
with scheduled pods; verify actual mounts/AZ and monitoring readiness before
migrations/apps. Controller/monitor changes remain maintenance-only. No webhook
or alert notification was sent during these checks.

## Cost and preserved stop controls

Reused eu-west-1 read-only catalog **2026-11-22T10:24:42Z** and account/quota/credit
capture **08:47:45Z**. No repeated AWS/account/release audit or eligibility promotion.

| Two fixed workers | Node USD/hour each | Five-day envelope | Captured credit remaining |
|---|---:|---:|---:|
| t3a.large | .0816 | $93.51 | $41.37 |
| t3.large | .0912 | $95.81 | $39.07 |
| **m6a.large** | **.0963** | **$97.03** | **$37.85** |

M6a adds **$3.52** over T3a for the conservative rounded envelope. Includes EKS,
40Gi worker +20Gi monitoring EBS, private ALB, RDS/durable storage, conservative
$18 RDS CPU-credit ceiling, NAT/IPv4/endpoints, EFS/KMS/secrets, $15 variable usage
and $8 cleanup. Kubernetes TLS/admin Secrets do not introduce new Secrets Manager
resources. RDS durability/backup/CA requirements remain unchanged.

M6a requires4 of captured8 standard vCPU, with29 secondary-IP-mode pod slots/node
and27 pod IPs/node (26 used /54 theoretical). Offerings in all three captured AZs
are not a guarantee of live capacity or Free-plan eligibility. Actual subnet IP
and CNI mode remain unverified. Retain $105 cap/$29 reserve: $7.97 cap room and
$8.85 reserve room before unresolved tax/coverage/usage. No hard cap is enforced
by AWS. Stop intake/start cleanup at projected **accrued** spend85 or remaining
credits49.89, whichever first; retain cleanup8 + lag12. Five days is a maximum,
not a promised duration: those unchanged thresholds may require an earlier stop.
Unknown costs/coverage, absent observation or unowned teardown => STOP/NO-GO.

## Checks and blockers

**14 targeted tests passed**: new monitoring/TLS/resource/network/RBAC/schema and
credit/failure checks, prior capacity regressions, preserved no-surge app resources,
and inherited fail-closed preflight. Native **Prometheus3.5 promtool** config,
rule and TLS-web checks and **Alertmanager0.28.1 amtool** config checks passed;
official archive checksums verified. All generated objects validated against
[Kubernetes1.35.0 OpenAPI](https://raw.githubusercontent.com/kubernetes/kubernetes/v1.35.0/api/openapi-spec/swagger.json)
with documented IntOrString normalization. Native web-config checks use an
explicitly synthetic temporary certificate; no real CA or TLS handshake is claimed.
Terraform validate and scoped format checks passed; HCL console tests cover T3,
T3a, M6a, empty/mixed pool rejection. No unchanged Go/frontend tests repeated.

**Owner/offline blockers:** real operator CIDRs/trust and secret/CA bindings;
third-party image acceptance; clean-source signed release. A prepared monitoring
renderer does not bind target secrets or accept an outdated image/release.

**Requires actual AWS/target verification:** M6a/free-plan/feature/promotion/tax
eligibility (unknown remains blocker); current quota/availability; two-zone node
placement and real allocatable/CNI/IP/ephemeral capacity; cold startup/load and
sustained headroom; installed controller admission/RBAC/CSI and RWO binding;
real EKS operator access, secret/migration/RDS readiness; TLS validation and all
scrape/alert/datasource paths; private egress/ALB target health; external operator
observation during monitor/node failure; complete lease-aware teardown and settled
billing. No node-loss safety guarantee and no deployment GO from offline fit.
Do not add acceptance pods, exporters, certificate controllers or log agents to
this budget. Use bounded checks through existing clients/operator port-forward
for TLS, then actual application paths for network-policy acceptance. Capture
node Allocatable, per-container top/requests/limits, Pending/OOM/pressure events,
volume space and response latencies during cold starts, steady load, ordered
migrations and one failed serialized update. The single Prometheus instance
cannot alert on its own total loss; operator observation is mandatory.

Exact batch files: `infrastructure/terraform/environments/dev/eks.tf` (only credit
mode/precondition); new `scripts/render-preview-monitoring.py`,
`scripts/check-preview-safety.py`, `tests/test_preview_safety.py`; this directory's
README, preview tfvars, monitoring binding template, safety-result.json and
validation.json. All prior-batch evidence is retained.
