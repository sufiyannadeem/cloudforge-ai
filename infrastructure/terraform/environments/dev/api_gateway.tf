# =============================================================================
# CloudForge AI — API Gateway HTTP API + VPC Link + Internal ALB
# =============================================================================
# Architecture:
#   Internet → API Gateway HTTP API (HTTPS, public endpoint, managed TLS)
#              → VPC Link (private, stays in AWS backbone)
#              → Internal ALB (scheme=internal, private subnets only)
#              → ASG-managed node targets :30443 → local ready frontend TLS endpoint
#
# The ALB has internal=true; tags do not enforce its scheme.
# The API Gateway endpoint is the sole public entry point; no ALB listener
# is exposed directly to the internet.
# =============================================================================

# -----------------------------------------------------------------------------
# 1. Security Group: Internal ALB
#    HTTPS443 from VPC Link; HTTPS30443 to the EKS node identity only.
# -----------------------------------------------------------------------------
resource "aws_security_group" "internal_alb" {
  name        = "${local.name_prefix}-internal-alb-sg"
  description = "Internal ALB for CloudForge AI — allows traffic only from API Gateway VPC Link ENIs within the VPC"
  vpc_id      = module.vpc.vpc_id

  ingress {
    description     = "Verified HTTPS from VPC Link ENIs"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [aws_security_group.vpc_link.id]
  }

  egress {
    description     = "Encrypted frontend NodePort on EKS nodes"
    from_port       = 30443
    to_port         = 30443
    protocol        = "tcp"
    security_groups = [aws_eks_cluster.main.vpc_config[0].cluster_security_group_id]
  }

  tags = merge(local.common_tags, {
    Name                      = "${local.name_prefix}-internal-alb-sg"
    "cloudforge.ai/component" = "internal-alb"
    # Explicit guard: this SG must only be attached to internal scheme ALBs.
    "cloudforge.ai/alb-scheme" = "internal"
  })
}

# Separate ENI identity: VPC Link sends verified HTTPS443 to the internal listener.
resource "aws_security_group" "vpc_link" {
  name        = "${local.name_prefix}-vpc-link-sg"
  description = "API Gateway VPC Link ENIs"
  vpc_id      = module.vpc.vpc_id
  tags        = local.common_tags
}

resource "aws_vpc_security_group_egress_rule" "vpc_link_alb" {
  security_group_id            = aws_security_group.vpc_link.id
  referenced_security_group_id = aws_security_group.internal_alb.id
  from_port                    = 443
  to_port                      = 443
  ip_protocol                  = "tcp"
}

# VPC CNI pods use node SGs unless Security Groups for Pods is enabled.
resource "aws_vpc_security_group_ingress_rule" "alb_frontend" {
  security_group_id            = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  referenced_security_group_id = aws_security_group.internal_alb.id
  from_port                    = 30443
  to_port                      = 30443
  ip_protocol                  = "tcp"
}

# -----------------------------------------------------------------------------
# 2. Internal Application Load Balancer
#    scheme = "internal" → never internet-facing; serves VPC-internal traffic only.
# -----------------------------------------------------------------------------
resource "aws_lb" "internal" {
  name                       = "${local.name_prefix}-internal-alb"
  internal                   = true # Non-internet-facing — mandatory requirement.
  load_balancer_type         = "application"
  drop_invalid_header_fields = true
  security_groups            = [aws_security_group.internal_alb.id]
  subnets                    = module.vpc.private_subnets

  access_logs {
    bucket  = var.alb_access_log_bucket
    prefix  = "cloudforge/internal-alb"
    enabled = true
  }

  tags = merge(local.common_tags, {
    Name                       = "${local.name_prefix}-internal-alb"
    "cloudforge.ai/component"  = "internal-alb"
    "cloudforge.ai/alb-scheme" = "internal"
  })
}

# -----------------------------------------------------------------------------
# 3. Target Group: HTTPS30443 to nodes with ready local frontend endpoints
#    Instance targets use the source-preserving frontend HTTPS NodePort.
# -----------------------------------------------------------------------------
resource "aws_lb_target_group" "frontend" {
  name_prefix = "cf-fe-"
  port        = 30443
  protocol    = "HTTPS"
  vpc_id      = module.vpc.vpc_id
  target_type = "instance"

  health_check {
    enabled             = true
    path                = "/login" # Existing unauthenticated frontend route; /health does not exist.
    protocol            = "HTTPS"
    port                = "traffic-port"
    healthy_threshold   = 2
    unhealthy_threshold = 3
    timeout             = 5
    interval            = 15
    matcher             = "200"
  }


  deregistration_delay = 30
  lifecycle { create_before_destroy = true }

  tags = merge(local.common_tags, {
    Name                      = "${local.name_prefix}-frontend-tg"
    "cloudforge.ai/component" = "frontend"
  })
}

# -----------------------------------------------------------------------------
# 4. Mandatory HTTPS listener. Historical resource address retained for state continuity.
# No plaintext listener or scanner exception. ALB target TLS encrypts but ALB does
# not validate target certificates; see the mandatory architecture acceptance record.
resource "aws_lb_listener" "internal_http" {
  load_balancer_arn = aws_lb.internal.arn
  port              = 443
  protocol          = "HTTPS"
  certificate_arn   = var.internal_alb_certificate_arn
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"

  lifecycle {
    precondition {
      condition     = startswith(var.internal_alb_certificate_arn, "arn:aws:acm:${var.aws_region}:")
      error_message = "The ALB certificate must be issued in the deployment region."
    }
    precondition {
      condition     = var.internal_alb_server_name == var.public_domain_name
      error_message = "The verified ALB hostname must match the approved public domain."
    }
  }

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.frontend.arn
  }

  tags = local.common_tags
}

# -----------------------------------------------------------------------------
# 5. VPC Link (HTTP API style — uses the internal ALB via subnet/SG ENIs)
# -----------------------------------------------------------------------------
resource "aws_apigatewayv2_vpc_link" "main" {
  name               = "${local.name_prefix}-vpc-link"
  security_group_ids = [aws_security_group.vpc_link.id]
  subnet_ids         = module.vpc.private_subnets

  tags = merge(local.common_tags, {
    Name = "${local.name_prefix}-vpc-link"
  })
}

# -----------------------------------------------------------------------------
# 6. API Gateway HTTP API
#    Mandatory exact ACM-backed custom domain; default execute-api access disabled.
# -----------------------------------------------------------------------------
resource "aws_apigatewayv2_api" "main" {
  name                         = "${local.name_prefix}-api"
  protocol_type                = "HTTP"
  disable_execute_api_endpoint = true
  description                  = "CloudForge AI public HTTP API — sole internet-facing entry point"

  cors_configuration {
    allow_origins = ["https://${var.public_domain_name}"]
    allow_methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    allow_headers = ["content-type", "authorization", "x-cloudforge-request-id"]
    max_age       = 300
  }

  tags = merge(local.common_tags, {
    Name                      = "${local.name_prefix}-api"
    "cloudforge.ai/component" = "api-gateway"
  })
}

# -----------------------------------------------------------------------------
# 7. CloudWatch Log Group for API Gateway access logs
# -----------------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "api_gateway" {
  name              = "/aws/apigateway/${local.name_prefix}"
  retention_in_days = 14

  tags = local.common_tags
}

# -----------------------------------------------------------------------------
# 9. API Gateway Integration: HTTP_PROXY → VPC Link → Internal ALB
# -----------------------------------------------------------------------------
resource "aws_apigatewayv2_integration" "frontend_proxy" {
  api_id           = aws_apigatewayv2_api.main.id
  integration_type = "HTTP_PROXY"

  integration_method = "ANY"
  integration_uri    = aws_lb_listener.internal_http.arn

  connection_type = "VPC_LINK"
  connection_id   = aws_apigatewayv2_vpc_link.main.id

  tls_config {
    server_name_to_verify = var.internal_alb_server_name
  }

  # Strip the stage prefix; forwarded headers are reserved by HTTP API mapping.
  request_parameters = {
    "overwrite:path"                             = "$request.path"
    "overwrite:header.x-cloudforge-edge-service" = "cloudforge"
  }

  payload_format_version = "1.0"
}

# -----------------------------------------------------------------------------
# 10. API Gateway Route: catch-all proxy to frontend
#     All paths /{proxy+} and / are forwarded through the VPC Link.
# -----------------------------------------------------------------------------
resource "aws_apigatewayv2_route" "proxy_all" {
  api_id             = aws_apigatewayv2_api.main.id
  authorization_type = "NONE" # Frontend session/RBAC/CSRF protects application routes.
  route_key          = "ANY /{proxy+}"
  target             = "integrations/${aws_apigatewayv2_integration.frontend_proxy.id}"
}

resource "aws_apigatewayv2_route" "root" {
  api_id             = aws_apigatewayv2_api.main.id
  authorization_type = "NONE" # Login, health and static assets must be reachable.
  route_key          = "ANY /"
  target             = "integrations/${aws_apigatewayv2_integration.frontend_proxy.id}"
}

# -----------------------------------------------------------------------------
# 11. API Gateway Stage ($default — auto-deployed)
# -----------------------------------------------------------------------------
resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.main.id
  name        = "$default"
  auto_deploy = true

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_gateway.arn
    format = jsonencode({
      requestId        = "$context.requestId"
      sourceIp         = "$context.identity.sourceIp"
      requestTime      = "$context.requestTime"
      httpMethod       = "$context.httpMethod"
      routeKey         = "$context.routeKey"
      status           = "$context.status"
      responseLength   = "$context.responseLength"
      integrationError = "$context.integrationErrorMessage"
    })
  }

  default_route_settings {
    throttling_burst_limit = var.api_gateway_throttle_burst
    throttling_rate_limit  = var.api_gateway_throttle_rate
  }

  tags = local.common_tags

}

# Attach the EKS-managed ASG, not a snapshot of instance IDs/pod IPs. ASG
# registers replacements and deregisters terminated instances automatically.
# Never enable ELB-based ASG replacement from application health alone.
resource "aws_autoscaling_attachment" "frontend" {
  autoscaling_group_name = one(aws_eks_node_group.default.resources[0].autoscaling_groups).name
  lb_target_group_arn    = aws_lb_target_group.frontend.arn
  lifecycle { create_before_destroy = true }
}
