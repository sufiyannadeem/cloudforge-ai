locals {
  name_prefix = "${var.project_name}-${var.environment}"

  common_tags = merge({
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "terraform"
  }, var.deployment_profile == "portfolio" ? { "cloudforge.ai/profile" = "portfolio", "cloudforge.ai/expires-at" = var.portfolio_expires_at } : {})

  ecr_repositories = {
    frontend               = "cloudforge/frontend"
    project_service        = "cloudforge/project-service"
    infrastructure_service = "cloudforge/infrastructure-service"
    deployment_service     = "cloudforge/deployment-service"
    aiops_service          = "cloudforge/aiops-service"
  }
}
