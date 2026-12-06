output "hybrid_parent_cidr" {
  description = "NetBox hybrid reservation (informational; never delegated as a whole)."
  value       = local.parent_cidr
}

output "aws_allocation_cidr" {
  description = "Validated AWS child allocation - the only CIDR Terraform may hand to AWS VPC IPAM (Stage 18H)."
  value       = local.child_cidr
}

output "aws_allocation_prefix_length" {
  value = var.intent.aws_allocation.prefix_length
}

output "region" {
  value = var.intent.aws_allocation.region
}

output "tags" {
  description = "Source-of-truth traceability tags for every AWS object created in 18H."
  value       = local.tags
}
