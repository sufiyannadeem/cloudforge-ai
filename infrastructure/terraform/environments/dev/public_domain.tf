# GoDaddy retains DNS authority. This module emits records; it never writes DNS.
variable "public_domain_name" {
  type    = string
  default = "cloudforge.nadeemsufiyan.in"
  validation {
    condition     = var.public_domain_name == "cloudforge.nadeemsufiyan.in"
    error_message = "Only the explicitly approved hostname is bound to this architecture."
  }
}
locals {
  edge_certificate_arn = var.internal_alb_certificate_arn
}
resource "aws_apigatewayv2_domain_name" "public" {
  domain_name = var.public_domain_name
  domain_name_configuration {
    certificate_arn = local.edge_certificate_arn
    endpoint_type   = "REGIONAL"
    security_policy = "TLS_1_2"
  }
  tags = local.common_tags
}
resource "aws_apigatewayv2_api_mapping" "public" {
  api_id      = aws_apigatewayv2_api.main.id
  domain_name = aws_apigatewayv2_domain_name.public.id
  stage       = aws_apigatewayv2_stage.default.id
}
output "godaddy_acm_validation_records" {
  description = "Existing reviewed ACM certificate; retain its DNS renewal records."
  value       = []
}
output "godaddy_application_cname" {
  value = { name = "cloudforge", type = "CNAME", value = aws_apigatewayv2_domain_name.public.domain_name_configuration[0].target_domain_name }
}
output "public_application_origin" { value = "https://${var.public_domain_name}" }
