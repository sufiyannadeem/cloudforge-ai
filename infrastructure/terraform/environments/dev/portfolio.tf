variable "deployment_profile" {
  type    = string
  default = "enterprise"
  validation {
    condition     = contains(["enterprise", "portfolio"], var.deployment_profile)
    error_message = "Select a separate explicit profile."
  }
}
variable "portfolio_expires_at" {
  type        = string
  default     = ""
  description = "Reviewed UTC teardown deadline tag; not an automatic shutdown or billing cap."
}
variable "runtime_endpoint_services" {
  type    = set(string)
  default = ["sts", "ec2", "monitoring"]
  validation {
    condition     = contains(var.runtime_endpoint_services, "sts") && length(setsubtract(var.runtime_endpoint_services, toset(["sts", "ec2", "monitoring"]))) == 0
    error_message = "IRSA needs STS; other AWS APIs need explicitly reviewed connectivity."
  }
}
locals {
  portfolio = var.deployment_profile == "portfolio"
}
# Pure preconditions, no extra AWS resource. Account/price/network evidence is NOT
# established by these syntactic bounds; independent release gates still deny execution.
resource "terraform_data" "portfolio_bounds" {
  count = local.portfolio ? 1 : 0
  lifecycle {
    precondition {
      condition = (local.internal_tls && var.aws_region == "eu-west-1" && var.project_name == "cf-portfolio" && var.environment == "dev" &&
        var.eks_node_min_size == 3 && var.eks_node_desired_size == 3 && var.eks_node_max_size == 3 &&
      var.eks_node_instance_types == tolist(["m7i-flex.large"]) && var.rds_instance_class == "db.t4g.small" && !var.rds_multi_az)
      error_message = "Portfolio requires exactly three m7i-flex.large workers, separate names, Ireland and a single-AZ DB."
    }
    precondition {
      condition = (var.rds_iam_authentication && var.manage_strict_vpc_cni && var.enable_nat_gateway && var.single_nat_gateway &&
      var.private_runtime_endpoints && var.runtime_endpoint_services == toset(["sts"]) && !var.enable_isolated_inference)
      error_message = "Preserve IAM/strict CNI and disabled external inference. Other APIs require the separately approved restricted proxy path."
    }
    precondition {
      condition     = var.alb_access_log_bucket != ""
      error_message = "Portfolio requires a reviewed same-region ALB access log bucket."
    }
    precondition {
      condition     = can(formatdate("YYYY-MM-DD'T'hh:mm:ssZ", var.portfolio_expires_at))
      error_message = "Bind an explicit UTC expiry and teardown owner before planning. Tags are not billing enforcement."
    }
  }
}

locals {
  internal_tls           = true
  internal_listener_port = 443
}
