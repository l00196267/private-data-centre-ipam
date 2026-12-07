output "netbox_intent" {
  description = "Validated NetBox intent consumed by this configuration."
  value = {
    hybrid_parent  = module.intent.hybrid_parent_cidr
    aws_allocation = module.intent.aws_allocation_cidr
    region         = module.intent.region
  }
}

output "ipam_id" {
  value = aws_vpc_ipam.hybrid.id
}

output "top_level_pool" {
  value = { id = aws_vpc_ipam_pool.top_level.id, cidr = aws_vpc_ipam_pool_cidr.top_level.cidr }
}

output "regional_pool" {
  value = { id = aws_vpc_ipam_pool.regional.id, cidr = aws_vpc_ipam_pool_cidr.regional.cidr }
}

output "vpc_allocations" {
  description = "CIDRs chosen by AWS IPAM - compared by the Stage 18I reconciliation (78-stage18i-hybrid-reconcile.py)"
  value       = { for v in aws_vpc.test : v.tags["Name"] => { id = v.id, cidr = v.cidr_block } }
}
