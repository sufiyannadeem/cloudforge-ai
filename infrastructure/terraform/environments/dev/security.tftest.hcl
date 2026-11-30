# Offline mocked plans only. Versions/ARNs are synthetic, never deployment inputs.
mock_provider "aws" {
  override_during = apply
  mock_resource "aws_launch_template" {
    defaults = { id = "lt-0123456789abcdef0", latest_version = 1 }
  }
  mock_resource "aws_security_group" {
    defaults = { id = "sg-00000000000000001" }
  }
  mock_resource "aws_eks_node_group" {
    defaults = { resources = [{ autoscaling_groups = [{ name = "fixture-asg" }], remote_access_security_group_id = "sg-00000000000000001" }] }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/fixture" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:eu-west-1:123456789012:key/00000000-0000-0000-0000-000000000001", key_id = "00000000-0000-0000-0000-000000000001" }
  }
  mock_resource "aws_lb_listener" {
    defaults = { arn = "arn:aws:elasticloadbalancing:eu-west-1:123456789012:listener/app/fixture/0000000000000001/0000000000000002" }
  }
  mock_resource "aws_lb" {
    defaults = { arn = "arn:aws:elasticloadbalancing:eu-west-1:123456789012:loadbalancer/app/fixture/0000000000000001" }
  }
  mock_resource "aws_lb_target_group" {
    defaults = { arn = "arn:aws:elasticloadbalancing:eu-west-1:123456789012:targetgroup/fixture/0000000000000001" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:eu-west-1:123456789012:log-group:fixture" }
  }
  mock_data "aws_caller_identity" {
    override_during = plan
    defaults        = { account_id = "123456789012" }
  }
  mock_resource "aws_db_instance" {
    defaults = { resource_id = "db-SYNTHETIC", address = "db.fixture.eu-west-1.rds.amazonaws.com" }
  }
  mock_resource "aws_iam_openid_connect_provider" {
    defaults = {
      url = "https://oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
      arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
    }
  }
}
override_resource {
  target          = aws_iam_openid_connect_provider.eks
  override_during = plan
  values = {
    url = "https://oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
    arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
  }
}
override_resource {
  target          = aws_db_instance.postgres
  override_during = plan
  values          = { resource_id = "db-SYNTHETIC" }
}
override_resource {
  target          = aws_eks_cluster.main
  override_during = plan
  values = {
    identity              = [{ oidc = [{ issuer = "https://oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE" }] }]
    certificate_authority = [{ data = "Zml4dHVyZQ==" }]
    vpc_config            = { cluster_security_group_id = "sg-00000000000000001", vpc_id = "vpc-0123456789abcdef0" }
  }
}

override_module {
  target = module.vpc
  outputs = {
    vpc_id                      = "vpc-0123456789abcdef0"
    private_subnets             = ["subnet-0123456789abcdef0", "subnet-0123456789abcdef1", "subnet-0123456789abcdef2"]
    public_subnets              = ["subnet-0123456789abcdef3", "subnet-0123456789abcdef4", "subnet-0123456789abcdef5"]
    private_subnets_cidr_blocks = ["10.40.10.0/24", "10.40.20.0/24", "10.40.30.0/24"]
  }
}
variables {
  internal_alb_certificate_arn   = "arn:aws:acm:eu-west-1:123456789012:certificate/00000000-0000-0000-0000-000000000001"
  eks_operator_role_arn          = "arn:aws:iam::123456789012:role/fixture-operator"
  eks_operator_security_group_id = "sg-00000000000000001"
}
run "legacy_profile_does_not_add_inference_or_iam" {
  command = plan
  assert {
    condition     = !aws_db_instance.postgres.iam_database_authentication_enabled && length(aws_iam_role.database_workload) == 0 && length(aws_eks_addon.strict_vpc_cni) == 0
    error_message = "Optional security integrations must not silently activate or add resources."
  }
}
run "exact_iam_identity_and_rds_resource_scope" {
  command = plan
  variables {
    rds_iam_authentication    = true
    enable_isolated_inference = true
    private_runtime_endpoints = true
    inference_secret_arns = {
      auth = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-auth-Abcdef"
      tls  = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-tls-Abcdef"
    }
  }
  assert {
    condition     = aws_db_instance.postgres.iam_database_authentication_enabled && jsondecode(aws_iam_role_policy.database_connect["inference"].policy).Statement[0].Resource == ["arn:aws:rds-db:eu-west-1:123456789012:dbuser:db-SYNTHETIC/cf_inference"]
    error_message = "Use RDS resource ID and exact database user, not identifier/wildcards."
  }
  assert {
    condition     = jsondecode(aws_iam_role.database_workload["inference"].assume_role_policy).Statement[0].Condition.StringEquals["oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE:sub"] == "system:serviceaccount:cloudforge:ai-inference" && jsondecode(aws_iam_role.database_workload["inference"].assume_role_policy).Statement[0].Condition.StringEquals["oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE:aud"] == "sts.amazonaws.com"
    error_message = "IRSA trust must match exact audience and service account."
  }
  assert {
    condition     = jsondecode(aws_iam_role_policy.inference_secrets["aiops-service"].policy).Statement[0].Resource == [var.inference_secret_arns["auth"]]
    error_message = "AIOps must never receive worker TLS or Gemini API secrets."
  }
}
run "strict_reviewed_cni_configuration" {
  command = plan
  variables {
    manage_strict_vpc_cni = true
    vpc_cni_addon_version = "v1.21.0-eksbuild.1" # Synthetic format fixture, not an approved build.
  }
  assert {
    condition     = jsondecode(aws_eks_addon.strict_vpc_cni[0].configuration_values).enableNetworkPolicy == "true" && jsondecode(aws_eks_addon.strict_vpc_cni[0].configuration_values).env.NETWORK_POLICY_ENFORCING_MODE == "strict"
    error_message = "Do not allow a default-allow Pod startup window."
  }
}
run "reject_legacy_kubernetes" {
  command = plan
  variables { eks_cluster_version = "1.34" }
  expect_failures = [var.eks_cluster_version]
}
run "reject_unreviewed_cni" {
  command = plan
  variables { manage_strict_vpc_cni = true }
  expect_failures = [var.vpc_cni_addon_version]
}
run "production_cannot_disable_destruction_guards" {
  command = plan
  variables {
    environment           = "prod"
    manage_strict_vpc_cni = true
    vpc_cni_addon_version = "v1.21.0-eksbuild.1"
  }
  expect_failures = [aws_db_instance.postgres]
}
run "production_explicit_recovery_identity" {
  command = plan
  variables {
    manage_strict_vpc_cni         = true
    vpc_cni_addon_version         = "v1.21.0-eksbuild.1"
    environment                   = "prod"
    rds_deletion_protection       = true
    rds_skip_final_snapshot       = false
    rds_final_snapshot_identifier = "cloudforge-final-fixture-001"
  }
  assert {
    condition     = aws_db_instance.postgres.deletion_protection && !aws_db_instance.postgres.skip_final_snapshot && aws_db_instance.postgres.final_snapshot_identifier == var.rds_final_snapshot_identifier
    error_message = "Production recovery snapshot identity must be explicit."
  }
}
run "reject_wildcard_inference_secret" {
  command = plan
  variables {
    rds_iam_authentication    = true
    enable_isolated_inference = true
    private_runtime_endpoints = true
    inference_secret_arns = {
      auth = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:*"
      tls  = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-tls-Abcdef"
    }
  }
  expect_failures = [var.inference_secret_arns]
}
run "existing_role_keeps_aws_duties_and_gets_only_db_attachment" {
  # AWS is fully mocked; this executes no cloud operations or real provisioning.
  command = apply
  variables {
    rds_iam_authentication       = true
    database_existing_role_names = { infrastructure-service = "fixture-existing" }
  }
  override_resource {
    target          = aws_iam_openid_connect_provider.eks
    override_during = apply
    values = {
      url = "https://oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
      arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
    }
  }
  override_resource {
    target          = aws_db_instance.postgres
    override_during = apply
    values          = { resource_id = "db-SYNTHETIC" }
  }
  override_resource {
    target          = aws_eks_cluster.main
    override_during = apply
    values = {
      identity              = [{ oidc = [{ issuer = "https://oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE" }] }]
      certificate_authority = [{ data = "Zml4dHVyZQ==" }]
      vpc_config            = { cluster_security_group_id = "sg-00000000000000001", vpc_id = "vpc-0123456789abcdef0" }
    }
  }
  override_data {
    override_during = plan
    target          = data.aws_iam_role.existing_database_workload["infrastructure-service"]
    values = {
      id  = "fixture-existing"
      arn = "arn:aws:iam::123456789012:role/fixture-existing"
      assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{
        Effect    = "Allow", Action = "sts:AssumeRoleWithWebIdentity", Principal = { Federated = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE" },
        Condition = { StringEquals = { "oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE:sub" = "system:serviceaccount:cloudforge:cloudforge-infrastructure-service", "oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE:aud" = "sts.amazonaws.com" } }
      }] })
    }
  }
  assert {
    condition     = !contains(keys(aws_iam_role.database_workload), "infrastructure-service") && aws_iam_role_policy.database_connect["infrastructure-service"].role == "fixture-existing"
    error_message = "Attach DB scope to reviewed existing role; never silently replace its unrelated AWS duties."
  }
}
run "broad_existing_role_trust_rejected" {
  # After the preceding mocked execution, broad trust must fail during planning.
  command = plan
  variables {
    rds_iam_authentication       = true
    database_existing_role_names = { infrastructure-service = "fixture-existing" }
  }
  override_resource {
    target          = aws_iam_openid_connect_provider.eks
    override_during = apply
    values = {
      url = "https://oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
      arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE"
    }
  }
  override_resource {
    target          = aws_db_instance.postgres
    override_during = apply
    values          = { resource_id = "db-SYNTHETIC" }
  }
  override_resource {
    target          = aws_eks_cluster.main
    override_during = apply
    values = {
      identity              = [{ oidc = [{ issuer = "https://oidc.eks.eu-west-1.amazonaws.com/id/FIXTURE" }] }]
      certificate_authority = [{ data = "Zml4dHVyZQ==" }]
      vpc_config            = { cluster_security_group_id = "sg-00000000000000001", vpc_id = "vpc-0123456789abcdef0" }
    }
  }
  override_data {
    override_during = plan
    target          = data.aws_iam_role.existing_database_workload["infrastructure-service"]
    values = {
      id                 = "fixture-existing"
      arn                = "arn:aws:iam::123456789012:role/fixture-existing"
      assume_role_policy = jsonencode({ Version = "2012-10-17", Statement = [{ Effect = "Allow", Action = "sts:AssumeRole", Principal = { AWS = "*" } }] })
    }
  }
  expect_failures = [data.aws_iam_role.existing_database_workload["infrastructure-service"]]
}

run "production_requires_strict_network" {
  command = plan
  variables {
    environment                   = "prod"
    rds_deletion_protection       = true
    rds_skip_final_snapshot       = false
    rds_final_snapshot_identifier = "cloudforge-final-fixture-002"
  }
  expect_failures = [aws_eks_cluster.main]
}

run "portfolio_tls_and_fixed_capacity" {
  command = plan
  variables {
    deployment_profile           = "portfolio"
    project_name                 = "cf-portfolio"
    eks_node_instance_types      = ["m7i-flex.large"]
    eks_node_min_size            = 3
    eks_node_desired_size        = 3
    eks_node_max_size            = 3
    rds_instance_class           = "db.t4g.small"
    rds_iam_authentication       = true
    manage_strict_vpc_cni        = true
    vpc_cni_addon_version        = "v1.21.0-eksbuild.1"
    private_runtime_endpoints    = true
    runtime_endpoint_services    = ["sts"]
    enable_nat_gateway           = true
    single_nat_gateway           = true
    alb_access_log_bucket        = "portfolio-alb-logs-fixture"
    portfolio_expires_at         = "2026-12-01T00:00:00Z"
    internal_alb_certificate_arn = "arn:aws:acm:eu-west-1:123456789012:certificate/00000000-0000-0000-0000-000000000001"
    internal_alb_server_name     = "cloudforge.nadeemsufiyan.in"
  }
  assert {
    condition     = aws_lb_listener.internal_http.protocol == "HTTPS" && aws_lb_listener.internal_http.port == 443 && aws_apigatewayv2_integration.frontend_proxy.tls_config[0].server_name_to_verify == "cloudforge.nadeemsufiyan.in"
    error_message = "The portfolio frontend hop requires verified HTTPS, never just a changed port."
  }
  assert {
    condition     = toset(keys(aws_vpc_endpoint.runtime)) == toset(["sts"]) && aws_eks_cluster.main.upgrade_policy[0].support_type == "STANDARD"
    error_message = "Only STS endpoint and standard EKS support were costed."
  }
  assert {
    condition     = aws_lb.internal.access_logs[0].enabled && aws_lb.internal.access_logs[0].bucket == "portfolio-alb-logs-fixture"
    error_message = "Portfolio access logs must use the reviewed delivery bucket."
  }
}
run "portfolio_incomplete_bindings_fail_closed" {
  command = plan
  variables {
    deployment_profile = "portfolio"
  }
  expect_failures = [terraform_data.portfolio_bounds]
}

run "mandatory_managed_domain_and_asg_targets" {
  command = plan
  variables { internal_alb_certificate_arn = "" }
  assert {
    condition     = aws_acm_certificate.edge[0].domain_name == "cloudforge.nadeemsufiyan.in" && aws_acm_certificate.edge[0].validation_method == "DNS" && aws_apigatewayv2_api.main.disable_execute_api_endpoint
    error_message = "ACM DNS validation and the exact regional custom-domain path are mandatory."
  }
  assert {
    condition     = aws_lb_target_group.frontend.target_type == "instance" && aws_lb_target_group.frontend.port == 30443 && aws_lb_target_group.frontend.protocol == "HTTPS" && aws_lb_target_group.frontend.health_check[0].protocol == "HTTPS"
    error_message = "ASG registration must use encrypted fixed NodePort health/data traffic."
  }
}
run "reject_unapproved_public_hostname" {
  command = plan
  variables { public_domain_name = "attacker.example.com" }
  expect_failures = [var.public_domain_name]
}

run "argocd_shared_edge_is_additive_and_routing_isolated" {
  command = plan
  override_resource {
    target          = aws_lb_listener.internal_http
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:eu-west-1:123456789012:listener/app/fixture/0000000000000001/0000000000000002" }
  }
  variables { enable_argocd_edge = true }
  assert {
    condition     = aws_lb_target_group.argocd[0].port == 30444 && aws_lb_target_group.argocd[0].protocol == "HTTPS" && aws_api_gateway_rest_api.argocd[0].disable_execute_api_endpoint
    error_message = "Argo requires isolated encrypted targets and custom domain only."
  }
  assert {
    condition     = aws_apigatewayv2_integration.frontend_proxy.request_parameters["overwrite:header.x-cloudforge-edge-service"] == "cloudforge" && alltrue([for integration in aws_api_gateway_integration.argocd : integration.request_parameters["integration.request.header.X-CloudForge-Edge-Service"] == "'argocd'" && integration.response_transfer_mode == "STREAM" && integration.timeout_milliseconds == 900000 && integration.type == "HTTP_PROXY" && integration.connection_id == aws_apigatewayv2_vpc_link.main.id && integration.integration_target == aws_lb.internal.arn])
    error_message = "Both APIs must overwrite caller routing headers; STREAM and shared private ALB/V2 link are mandatory."
  }
}
