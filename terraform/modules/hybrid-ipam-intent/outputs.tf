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
  description = "NetBox traceability values (informational, for 18I reconciliation; 18H-A applies only the generic academic tags)."
  value       = local.tags
}

output "netbox_reservation" {
  description = "Approved NetBox child reservation behind the AWS allocation (Stage 18H-A)."
  value = {
    recorded_in_netbox = try(var.intent.aws_allocation.recorded_in_netbox, false)
    netbox_id          = try(var.intent.aws_allocation.netbox_id, null)
    netbox_state       = try(var.intent.aws_allocation.netbox_state, "candidate")
    aws_state          = try(var.intent.aws_allocation.aws_state, "unknown")
  }
}

output "environment" {
  value = var.intent.environment
}
