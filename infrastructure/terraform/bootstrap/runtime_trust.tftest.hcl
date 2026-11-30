mock_provider "aws" {
  override_during = plan
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::cloudforge-test-tfstate" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_partition" {
    defaults = { partition = "aws" }
  }
}

variables {
  state_backend_writer_arns    = ["arn:aws:iam::123456789012:role/fixture-backend"]
  state_kms_key_arn            = "arn:aws:kms:eu-west-1:123456789012:key/00000000-0000-0000-0000-000000000001"
  state_key_administrator_arns = ["arn:aws:iam::123456789012:role/fixture-state-administrator"]
  account_id                   = "123456789012"
  state_bucket_name            = "cloudforge-test-tfstate"
  state_access_log_bucket_name = "cloudforge-test-access-logs"
}

run "only_the_configured_service_account_can_federate" {
  command = plan
  variables {
    runtime_oidc_provider_arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/EXAMPLE"
  }
  assert {
    condition     = one(jsondecode(aws_iam_role.infrastructure_service_runtime.assume_role_policy).Statement).Condition.StringEquals["oidc.eks.eu-west-1.amazonaws.com/id/EXAMPLE:sub"] == "system:serviceaccount:cloudforge:cloudforge-infrastructure-service"
    error_message = "The EKS trust policy must check the exact Kubernetes service account."
  }
  assert {
    condition     = one(jsondecode(aws_iam_role.infrastructure_service_runtime.assume_role_policy).Statement).Condition.StringEquals["oidc.eks.eu-west-1.amazonaws.com/id/EXAMPLE:aud"] == "sts.amazonaws.com"
    error_message = "The EKS trust policy must check the STS audience."
  }
}

run "existing_iam_role_trust_remains_supported" {
  command = plan
  variables {
    runtime_principal_arn = "arn:aws:iam::123456789012:role/workload"
  }
  assert {
    condition     = one(jsondecode(aws_iam_role.infrastructure_service_runtime.assume_role_policy).Statement).Principal.AWS == var.runtime_principal_arn
    error_message = "Only the configured workload role may assume the runtime role."
  }
}

run "resource_policies_have_scoped_lifecycle_and_state_access" {
  command = plan
  variables {
    runtime_principal_arn = "arn:aws:iam::123456789012:role/workload"
  }
  assert {
    condition     = length(aws_iam_policy.scoped_provisioning.policy) <= 6144 && length(aws_iam_policy.eks_provisioning.policy) <= 6144
    error_message = "Managed IAM policies must fit within the AWS size limit."
  }
  assert {
    condition     = one([for s in jsondecode(aws_iam_policy.scoped_provisioning.policy).Statement : s if s.Sid == "ManageTaggedInstances"]).Condition.StringEquals["aws:ResourceTag/CloudForge"] == "true"
    error_message = "Termination must be restricted to CloudForge-managed instances."
  }
  assert {
    condition     = toset(one([for s in jsondecode(aws_iam_policy.eks_provisioning.policy).Statement : s if s.Sid == "PassTaggedEKSRolesOnlyToEKS"]).Condition.StringEquals["iam:PassedToService"]) == toset(["eks.amazonaws.com", "ec2.amazonaws.com"])
    error_message = "PassRole must be restricted to the EKS and EC2 services."
  }
  assert {
    condition     = !contains(one([for s in jsondecode(aws_iam_policy.terraform_state_backend.policy).Statement : s if s.Sid == "StateObjects"]).Action, "s3:DeleteObject")
    error_message = "The runtime may delete the lockfile but cannot delete state objects."
  }
}

run "s3_is_disabled_without_an_explicit_bucket_allowlist" {
  command = plan
  variables {
    runtime_principal_arn = "arn:aws:iam::123456789012:role/workload"
  }
  assert {
    condition     = length([for s in jsondecode(aws_iam_policy.scoped_provisioning.policy).Statement : s if s.Sid == "ManageApplicationBuckets"]) == 0
    error_message = "S3 provisioning must not receive a wildcard bucket namespace by default."
  }
}

run "secret_sync_is_exact_and_separate_from_the_application" {
  command = plan
  variables {
    runtime_oidc_provider_arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/EXAMPLE"
    application_bucket_names  = ["cloudforge-test-application"]
    secret_sync_secret_arns   = ["arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-Abcdef"]
    secret_sync_kms_key_arns  = ["arn:aws:kms:eu-west-1:123456789012:key/00000000-0000-0000-0000-000000000001"]
  }
  assert {
    condition     = one([for s in jsondecode(aws_iam_policy.scoped_provisioning.policy).Statement : s if s.Sid == "ManageApplicationBuckets"]).Resource == ["arn:aws:s3:::cloudforge-test-application"]
    error_message = "Only reviewed application bucket names may receive lifecycle permissions."
  }
  assert {
    condition     = one(jsondecode(aws_iam_role.secret_sync[0].assume_role_policy).Statement).Condition.StringEquals["oidc.eks.eu-west-1.amazonaws.com/id/EXAMPLE:sub"] == "system:serviceaccount:cloudforge:cloudforge-secret-sync"
    error_message = "The secret-sync role must not trust application service accounts."
  }
  assert {
    condition     = toset(jsondecode(aws_iam_role_policy.secret_sync[0].policy).Statement[0].Resource) == var.secret_sync_secret_arns
    error_message = "Secrets access must match exact approved ARNs."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.secret_sync[0].policy).Statement[1].Condition.StringEquals["kms:ViaService"] == "secretsmanager.eu-west-1.amazonaws.com"
    error_message = "Decrypt must be usable only through regional Secrets Manager."
  }
}

run "wildcard_secret_arns_are_rejected" {
  command = plan
  variables {
    runtime_oidc_provider_arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/EXAMPLE"
    secret_sync_secret_arns   = ["arn:aws:secretsmanager:eu-west-1:123456789012:secret:*"]
  }
  expect_failures = [var.secret_sync_secret_arns]
}

run "state_access_logging_is_bound_to_approved_destination" {
  command = plan
  variables {
    runtime_principal_arn = "arn:aws:iam::123456789012:role/workload"
  }
  assert {
    condition     = aws_s3_bucket_logging.terraform_state.target_bucket == var.state_access_log_bucket_name && aws_s3_bucket_logging.terraform_state.target_prefix == "terraform-state/${var.state_bucket_name}/" && aws_s3_bucket_logging.terraform_state.expected_bucket_owner == var.account_id
    error_message = "State access logging must use the approved destination, state-specific prefix and expected account."
  }
}

run "state_bucket_cannot_log_to_itself" {
  command = plan
  variables {
    runtime_principal_arn        = "arn:aws:iam::123456789012:role/workload"
    state_access_log_bucket_name = "cloudforge-test-tfstate"
  }
  expect_failures = [var.state_access_log_bucket_name]
}

run "state_cmk_scopes_writers_and_readonly_drift" {
  command = plan
  variables {
    runtime_principal_arn = "arn:aws:iam::123456789012:role/fixture-runtime"
    state_kms_key_arn     = "arn:aws:kms:eu-west-1:123456789012:key/00000000-0000-0000-0000-000000000001"
  }
  assert {
    condition     = one(one(aws_s3_bucket_server_side_encryption_configuration.terraform_state.rule).apply_server_side_encryption_by_default).sse_algorithm == "aws:kms"
    error_message = "Bound state CMK must enable SSE-KMS."
  }
}

run "no_missing_or_wildcard_cmk" {
  command = plan
  variables {
    runtime_principal_arn = "arn:aws:iam::123456789012:role/fixture-runtime"
    state_kms_key_arn     = "*"
  }
  expect_failures = [var.state_kms_key_arn]
}
run "key_policy_has_no_deletion_or_broad_service_delegation" {
  command = plan
  override_resource {
    target          = aws_iam_role.infrastructure_service_runtime
    override_during = plan
    values          = { arn = "arn:aws:iam::123456789012:role/fixture-runtime" }
  }
  variables {
    runtime_principal_arn = "arn:aws:iam::123456789012:role/fixture-runtime"
  }
  assert {
    condition     = !strcontains(aws_kms_key_policy.state.policy, "kms:ScheduleKeyDeletion") && !strcontains(aws_kms_key_policy.state.policy, "kms:DisableKey") && strcontains(aws_kms_key_policy.state.policy, "kms:ViaService") && !aws_kms_key_policy.state.bypass_policy_lockout_safety_check
    error_message = "State key must retain safety check and scoped via-S3 access without destructive permissions."
  }
}
