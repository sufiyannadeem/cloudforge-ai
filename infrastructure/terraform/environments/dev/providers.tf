provider "aws" {
  region = var.aws_region

  default_tags {
    tags = merge({
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform"
      Repository  = "cloudforge-ai"
    }, var.deployment_run_id != "" ? { DeploymentRun = var.deployment_run_id } : {})
  }
}
