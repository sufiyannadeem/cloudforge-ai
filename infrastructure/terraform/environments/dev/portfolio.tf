variable "deployment_profile" {
  type    = string
  default = "enterprise"
  validation {
    condition     = contains(["enterprise", "portfolio"], var.deployment_profile)
    error_message = "Select a separate explicit profile."
  }
}
variable "deployment_run_id" {
  type        = string
  default     = ""
  description = "Unique deployment-run ownership tag (cf-p2c-...) applied to all portfolio AWS resources."
  validation {
    condition     = var.deployment_run_id == "" || can(regex("^cf-p2c-[a-z0-9-]+$", var.deployment_run_id))
    error_message = "deployment_run_id must be empty or match ^cf-p2c-[a-z0-9-]+$."
  }
}
variable "portfolio_expires_at" {
  type        = string
  default     = ""
  description = "Reviewed UTC teardown deadline tag (T0 + 108h max); not an automatic shutdown or billing cap."
}
variable "portfolio_setup_hours" {
  type    = number
  default = 6
  validation {
    condition     = var.portfolio_setup_hours >= 0 && var.portfolio_setup_hours <= 6
    error_message = "Portfolio reserves at most 6 hours for setup and acceptance before aborting."
  }
}
variable "portfolio_healthy_hours" {
  type    = number
  default = 96
  validation {
    condition     = var.portfolio_healthy_hours >= 96
    error_message = "Portfolio requires a minimum 96-hour continuous healthy operation window after acceptance."
  }
}
variable "portfolio_teardown_hours" {
  type    = number
  default = 6
  validation {
    condition     = var.portfolio_teardown_hours >= 6
    error_message = "Portfolio reserves at least 6 hours for ordered teardown and verification."
  }
}
variable "iam_permissions_boundary_arn" {
  type        = string
  default     = ""
  description = "Permissions boundary ARN attached to Terraform-created IAM roles in portfolio deployments."
  validation {
    condition     = var.iam_permissions_boundary_arn == "" || can(regex("^arn:aws:iam::[0-9]{12}:policy/[A-Za-z0-9+=,.@_/-]+$", var.iam_permissions_boundary_arn))
    error_message = "iam_permissions_boundary_arn must be empty or a valid IAM policy ARN."
  }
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
        can(regex("^cf-p2c-[a-z0-9-]+$", var.deployment_run_id)) &&
        endswith(var.iam_permissions_boundary_arn, ":policy/CloudForgeDeployPermissionsBoundary") &&
        var.eks_node_min_size == 4 && var.eks_node_desired_size == 4 && var.eks_node_max_size == 4 &&
      var.eks_node_instance_types == tolist(["m7i-flex.large"]) && var.rds_instance_class == "db.t4g.small" && !var.rds_multi_az)
      error_message = "Portfolio requires unique deployment_run_id (cf-p2c-*), CloudForgeDeployPermissionsBoundary, exactly four m7i-flex.large workers, separate names, Ireland and a single-AZ DB."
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
    precondition {
      condition     = (var.portfolio_setup_hours + var.portfolio_healthy_hours + var.portfolio_teardown_hours) <= 108
      error_message = "Total planned lifetime (setup + >=96h healthy + >=6h teardown) must not exceed 108 hours."
    }
  }
}

locals {
  internal_tls           = true
  internal_listener_port = 443
}
