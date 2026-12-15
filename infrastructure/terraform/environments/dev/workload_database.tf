# Opt-in source configuration only. No database password or IAM token in state.
variable "rds_iam_authentication" {
  type        = bool
  default     = false
  description = "Enable only with reviewed workload bindings and DBA 006_rds_iam.sql. Password and IAM profiles must not be mixed."
}
variable "enable_isolated_inference" {
  type        = bool
  default     = false
  description = "Package the disabled-provider worker; never authorizes external inference."
  validation {
    condition     = !var.enable_isolated_inference || (var.rds_iam_authentication && var.private_runtime_endpoints)
    error_message = "The isolated worker requires RDS IAM and reviewed private regional endpoints."
  }
}
variable "inference_secret_arns" {
  type        = map(string)
  default     = {}
  description = "Exact internal request-key and worker TLS secret ARNs, never a provider API secret."
  validation {
    condition = !var.enable_isolated_inference || (
      toset(keys(var.inference_secret_arns)) == toset(["auth", "tls"]) &&
      length(toset(values(var.inference_secret_arns))) == 2 &&
      alltrue([for arn in values(var.inference_secret_arns) : can(regex("^arn:aws:secretsmanager:${var.aws_region}:[0-9]{12}:secret:[A-Za-z0-9/_+=.@-]+$", arn))])
    )
    error_message = "Bind two distinct exact regional secret ARNs. No wildcards."
  }
}
variable "inference_kms_key_arn" {
  type        = string
  default     = ""
  description = "Optional exact CMK for the two related secrets; no wildcard decrypt."
  validation {
    condition     = var.inference_kms_key_arn == "" || can(regex("^arn:aws:kms:${var.aws_region}:[0-9]{12}:key/[a-f0-9-]+$", var.inference_kms_key_arn))
    error_message = "Use an exact regional KMS key ARN."
  }
}

variable "database_existing_role_names" {
  type        = map(string)
  default     = {}
  description = "Reviewed existing IRSA roles for workloads with other AWS duties. Preserve their existing narrow policies and attach only exact DB login. Actual trust is checked, never supplied as an assertion."
  validation {
    condition     = alltrue([for name, role in var.database_existing_role_names : contains(["project-service", "infrastructure-service", "deployment-service", "aiops-service", "finops-service", "migrator", "drift", "inference"], name) && can(regex("^[A-Za-z0-9+=,.@_-]{1,64}$", role))])
    error_message = "Use explicit known workload keys and exact IAM role names."
  }
}
data "aws_caller_identity" "database_identity" {}
locals {
  database_workloads = var.rds_iam_authentication ? merge({
    project-service        = { sa = "cloudforge-project-service", users = ["cf_project"] }
    infrastructure-service = { sa = "cloudforge-infrastructure-service", users = ["cf_infrastructure"] }
    deployment-service     = { sa = "cloudforge-deployment-service", users = ["cf_deployment"] }
    aiops-service          = { sa = "cloudforge-aiops-service", users = ["cf_aiops"] }
    finops-service         = { sa = "cloudforge-finops-service", users = ["cf_finops_project", "cf_finops_audit"] }
    migrator               = { sa = "cloudforge-migrator", users = ["cf_migrator"] }
    drift                  = { sa = "cloudforge-drift", users = ["cf_drift"] }
    }, var.enable_isolated_inference ? {
    inference = { sa = "ai-inference", users = ["cf_inference"] }
  } : {}) : {}
  database_oidc = replace(aws_iam_openid_connect_provider.eks.url, "https://", "")
}
resource "aws_iam_role" "database_workload" {
  for_each             = { for name, workload in local.database_workloads : name => workload if !contains(keys(var.database_existing_role_names), name) }
  name                 = "${local.name_prefix}-db-${each.key}"
  permissions_boundary = var.iam_permissions_boundary_arn != "" ? var.iam_permissions_boundary_arn : null
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow", Action = "sts:AssumeRoleWithWebIdentity"
      Principal = { Federated = aws_iam_openid_connect_provider.eks.arn }
      Condition = { StringEquals = {
        "${local.database_oidc}:aud" = "sts.amazonaws.com"
        "${local.database_oidc}:sub" = "system:serviceaccount:cloudforge:${each.value.sa}"
      } }
    }]
  })
  tags = local.common_tags
}
data "aws_iam_role" "existing_database_workload" {
  for_each = { for name, workload in local.database_workloads : name => workload if contains(keys(var.database_existing_role_names), name) }
  name     = var.database_existing_role_names[each.key]
  lifecycle {
    postcondition {
      condition = try(length(jsondecode(self.assume_role_policy).Statement) == 1 &&
        jsondecode(self.assume_role_policy).Statement[0].Effect == "Allow" &&
        jsondecode(self.assume_role_policy).Statement[0].Action == "sts:AssumeRoleWithWebIdentity" &&
        jsondecode(self.assume_role_policy).Statement[0].Principal == { Federated = aws_iam_openid_connect_provider.eks.arn } &&
        jsondecode(self.assume_role_policy).Statement[0].Condition == { StringEquals = {
          "${local.database_oidc}:sub" = "system:serviceaccount:cloudforge:${each.value.sa}"
          "${local.database_oidc}:aud" = "sts.amazonaws.com"
      } }, false)
      error_message = "Existing role must trust only the exact EKS provider, audience and workload service account. Review broader/legacy trust separately."
    }
  }
}
locals {
  effective_database_roles = merge(
    { for name, role in aws_iam_role.database_workload : name => { id = role.id, arn = role.arn } },
    { for name, role in data.aws_iam_role.existing_database_workload : name => { id = var.database_existing_role_names[name], arn = role.arn } }
  )
}
resource "aws_iam_role_policy" "database_connect" {
  for_each = local.database_workloads
  name     = "exact-database-login"
  role     = local.effective_database_roles[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow", Action = ["rds-db:connect"]
      Resource = [for user in each.value.users : "arn:aws:rds-db:${var.aws_region}:${data.aws_caller_identity.database_identity.account_id}:dbuser:${aws_db_instance.postgres.resource_id}/${user}"]
    }]
  })
}
resource "aws_iam_role_policy" "inference_secrets" {
  for_each = var.enable_isolated_inference ? {
    inference     = values(var.inference_secret_arns)
    aiops-service = [var.inference_secret_arns["auth"]]
  } : {}
  lifecycle {
    precondition {
      condition     = alltrue([for arn in each.value : startswith(arn, "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.database_identity.account_id}:secret:")]) && (var.inference_kms_key_arn == "" || startswith(var.inference_kms_key_arn, "arn:aws:kms:${var.aws_region}:${data.aws_caller_identity.database_identity.account_id}:key/"))
      error_message = "Inference secrets and CMK must belong to the exact deployment account."
    }
  }
  name = "exact-isolated-inference-secrets"
  role = local.effective_database_roles[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat([{
      Effect = "Allow", Action = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"], Resource = each.value
      }], var.inference_kms_key_arn != "" ? [{
      Effect = "Allow", Action = ["kms:Decrypt"], Resource = [var.inference_kms_key_arn]
      Condition = { StringEquals = {
        "kms:ViaService"                  = "secretsmanager.${var.aws_region}.amazonaws.com"
        "kms:EncryptionContext:SecretARN" = each.value
      } }
    }] : [])
  })
}
output "database_workload_role_arns" {
  value       = { for name, role in local.effective_database_roles : name => role.arn }
  description = "Database-only IRSA roles. Existing provisioning/state and FinOps AWS read policies require separate exact attachments before replacing runtime roles."
}
output "rds_database_resource_id" { value = aws_db_instance.postgres.resource_id }

variable "rds_final_snapshot_identifier" {
  type        = string
  default     = null
  description = "Explicit independently reviewed unique final snapshot name; no timestamps or automatic replacement."
  validation {
    condition     = var.rds_final_snapshot_identifier == null || can(regex("^cloudforge-final-[a-z0-9][a-z0-9-]{0,40}[a-z0-9]$", var.rds_final_snapshot_identifier))
    error_message = "Use a unique reviewed cloudforge-final- snapshot identifier."
  }
}
