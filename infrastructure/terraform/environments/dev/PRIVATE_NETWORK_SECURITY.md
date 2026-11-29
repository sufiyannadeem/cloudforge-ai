# Private ingress security

Public requests use HTTPS API Gateway and the VPC Link connects to the internal
ALB on HTTPS 443. API Gateway uses the configured certificate hostname for SNI
and certificate validation. The dedicated VPC Link security group can reach
only the ALB on port 443. The internal ALB forwards over HTTPS to private
frontend pod IPs on port 30443. ALB target encryption does not validate backend
certificates. Invalid headers are dropped.

Supply an existing issued, publicly trusted regional ACM certificate and the
exact covered hostname. The existing API Gateway public endpoint stays in place.
Use an approved non-exportable ACM certificate and verify DNS validation and
renewal ownership before deployment. Supply an existing private, same-region
SSE-S3 bucket with reviewed log delivery policy and bounded retention. See the
[release checklist](../../../../deploy/RELEASE_CHECKLIST.md) for delivery checks.
Validate successful HTTPS and rejection of mismatched or untrusted certificates
during separately authorized acceptance.

Regression checks require HTTPS, hostname verification, access logging and the
source and target security-group boundaries. An unsafe fixture must still
trigger all five network misconfiguration checks.

## EKS management and service traffic

The EKS management endpoint is always private; the legacy public toggle must be
false and legacy public CIDRs empty. The resource explicitly sets the otherwise
inert public allowlist to the VPC CIDR to avoid AWS's default0.0.0.0/0. That list
**does not authorize private endpoint access**. An existing VPC-connected
operator needs working private routing/DNS, the reviewed operator IAM access entry
and its real SG ID. Only that SG gets TCP443 ingress on the additional control-plane
SG. No new operator compute, bastion, VPN, public endpoint or chargeable service
is provisioned by this change. Missing operator identity/network bindings fail closed.

The additional control-plane SG initiates traffic only to private node subnet
CIDRs: TCP443/10250 for API/kubelet, TCP9443 for LBC admission, TCP10251 for the
managed metrics-server API, and TCP/UDP53 for DNS. Real installed addon ports,
webhook reachability and private operator access require target acceptance.
Storage SGs have explicit egress=[]: PostgreSQL/EFS return traffic uses the
statefulness of allowed inbound5432/2049 connections. Database durability,
encryption, backup settings and EFS persistence are unchanged.

**Important boundary:** AWS EKS also creates/attaches its own cluster SG with
service-managed default rules. These Terraform edits restrict the explicitly
managed additional SG; SG permissions are a union, so they do not revoke a broad
rule on another attached SG. Actual generated-cluster/node SG rules and required
node registry/NAT egress remain a mandatory live review before deployment. Do not
claim that a clean source scan proves effective AWS SG isolation, or add local-exec
AWS rule mutations to conceal that prerequisite. No AWS account was accessed here.

References:
- https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-private.html
- https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html
- https://docs.aws.amazon.com/eks/latest/userguide/sec-group-reqs.html
