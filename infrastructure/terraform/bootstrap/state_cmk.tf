variable "state_kms_key_arn" {
  type        = string
  description = "Required existing exact state CMK. Bootstrap/key-policy migration requires separate approval; never create an unencrypted fallback."
  validation {
    condition     = can(regex("^arn:aws:kms:${var.aws_region}:${var.account_id}:key/[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$", var.state_kms_key_arn))
    error_message = "Bind the exact regional/account CMK UUID ARN."
  }
}
variable "state_key_administrator_arns" {
  type        = set(string)
  description = "Independently reviewed existing administrator/recovery IAM roles, including the actual apply role. No deletion/disable grants."
  validation {
    condition     = length(var.state_key_administrator_arns) > 0 && alltrue([for arn in var.state_key_administrator_arns : can(regex("^arn:aws:iam::${var.account_id}:role/[A-Za-z0-9+=,.@_/-]+$", arn))])
    error_message = "Exact same-account administrator IAM role ARNs required."
  }
}
variable "state_backend_writer_arns" {
  type = set(string)
  validation {
    condition     = length(var.state_backend_writer_arns) > 0 && alltrue([for arn in var.state_backend_writer_arns : can(regex("^arn:aws:iam::${var.account_id}:role/[A-Za-z0-9+=,.@_/-]+$", arn))])
    error_message = "Bind the exact existing Terraform backend execution IAM roles."
  }
}
variable "state_recovery_reader_arns" {
  type    = set(string)
  default = []
  validation {
    condition     = alltrue([for arn in var.state_recovery_reader_arns : can(regex("^arn:aws:iam::${var.account_id}:role/[A-Za-z0-9+=,.@_/-]+$", arn))])
    error_message = "Exact same-account recovery IAM roles only."
  }
}
locals {
  state_key_condition = { StringEquals = {
    "kms:ViaService"                   = "s3.${var.aws_region}.amazonaws.com"
    "kms:EncryptionContext:aws:s3:arn" = aws_s3_bucket.terraform_state.arn
  } }
}
# Attached only to the exact EXISTING key. Wildcard Resource in a KMS key policy
# means this key, not all keys. Existing policies must be inventoried before apply;
# do not overwrite other legitimate users of a shared key. Prefer a dedicated key.
resource "aws_kms_key_policy" "state" {
  key_id                             = var.state_kms_key_arn
  bypass_policy_lockout_safety_check = false
  policy = jsonencode({ Version = "2012-10-17", Statement = concat([
    { Sid = "ReviewedAdministrators", Effect = "Allow", Principal = { AWS = sort(tolist(var.state_key_administrator_arns)) }, Action = ["kms:DescribeKey", "kms:GetKeyPolicy", "kms:PutKeyPolicy", "kms:EnableKeyRotation", "kms:GetKeyRotationStatus", "kms:ListResourceTags"], Resource = "*" },
    { Sid = "StateWriterViaS3Only", Effect = "Allow", Principal = { AWS = concat([aws_iam_role.infrastructure_service_runtime.arn], sort(tolist(var.state_backend_writer_arns))) }, Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = "*", Condition = local.state_key_condition }
  ], var.enable_drift_reader ? [{ Sid = "DriftReadOnly", Effect = "Allow", Principal = { AWS = aws_iam_role.drift_reader[0].arn }, Action = ["kms:Decrypt"], Resource = "*", Condition = local.state_key_condition }] : [], length(var.state_recovery_reader_arns) > 0 ? [{ Sid = "RecoveryReadOnly", Effect = "Allow", Principal = { AWS = sort(tolist(var.state_recovery_reader_arns)) }, Action = ["kms:Decrypt"], Resource = "*", Condition = local.state_key_condition }] : []) })
  lifecycle { prevent_destroy = true }
}
