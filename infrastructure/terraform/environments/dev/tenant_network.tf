variable "manage_strict_vpc_cni" {
  type        = bool
  default     = false
  description = "Explicit adoption only, after CoreDNS/controller policy review. No automatic takeover of existing CNI."
}
variable "vpc_cni_addon_version" {
  type        = string
  default     = ""
  description = "Exact independently reviewed EKS-compatible VPC CNI >=1.21 eksbuild version; do not discover latest at apply."
  validation {
    condition     = !var.manage_strict_vpc_cni || can(regex("^v1\\.(2[1-9]|[3-9][0-9])\\.[0-9]+-eksbuild\\.[0-9]+$", var.vpc_cni_addon_version))
    error_message = "Review an exact VPC CNI >=1.21 EKS build before adoption."
  }
}
resource "aws_eks_addon" "strict_vpc_cni" {
  count         = var.manage_strict_vpc_cni ? 1 : 0
  cluster_name  = aws_eks_cluster.main.name
  addon_name    = "vpc-cni"
  addon_version = var.vpc_cni_addon_version
  # Never overwrite unreviewed live settings during adoption/update.
  resolve_conflicts_on_create = "NONE"
  resolve_conflicts_on_update = "NONE"
  configuration_values = jsonencode({
    enableNetworkPolicy = "true"
    env                 = { NETWORK_POLICY_ENFORCING_MODE = "strict" }
  })
  depends_on = [aws_eks_node_group.default]
}
