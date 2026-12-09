# Bounded AWS VPC IPAM - Stage 18H-A: real plan validated; Stage 18H-B: applied from the exact saved plan and verified.
#
#   NetBox (private DC source of truth)
#     10.100.0.0/16  status=reserved role=hybrid          (stays in NetBox; never delegated as a whole)
#       -> 10.100.0.0/20 reserved IN NETBOX first (18H-A, CHG-18H-A-AWS-IPAM-RESERVATION), then exported
#          by the read-only exporter (validated, overlap-free; module.intent.aws_allocation_cidr)
#   AWS VPC IPAM (Advanced tier - private IPv4 pools are not in Free tier)
#     top-level pool   = AWS child                         (private scope, locale = none)
#     regional pool    /regional_pool_netmask from it      (locale = intent region)
#     VPC allocation   0 by default, 1 empty /24 maximum   (no hand-picked CIDRs; no workloads)
#
# Cost: Advanced tier bills per ACTIVE IP managed per hour (IP on an ENI attached to a resource). Pools and an empty VPC
# add no active IPs, but IPAM also counts active IPs of existing VPCs in the operating region (see 18H-A preflight).
# No application workloads or virtual machines are part of this artifact.
#
# Stage 18J-B0 (authorised metadata-only presentation correction): resource-specific Name tags and descriptions only.
# The generic governance tags stay in the provider default_tags (intent.tf); no CIDR, scope, region or policy change.

data "aws_region" "current" {}

locals {
  region_code = lookup({ "eu-west-1" = "euw1" }, data.aws_region.current.name, replace(data.aws_region.current.name, "-", ""))
}

resource "aws_vpc_ipam" "hybrid" {
  description = "Private data-centre hybrid IPAM research environment governed by NetBox."
  tier        = "advanced"

  operating_regions {
    region_name = data.aws_region.current.name
  }

  tags = { Name = "pdc-ipam-${local.region_code}" }
}

resource "aws_vpc_ipam_pool" "top_level" {
  address_family = "ipv4"
  ipam_scope_id  = aws_vpc_ipam.hybrid.private_default_scope_id
  description    = "Top-level private hybrid address pool governed by NetBox intent."

  tags = { Name = "pdc-ipam-top-private" }
}

resource "aws_vpc_ipam_pool_cidr" "top_level" {
  ipam_pool_id = aws_vpc_ipam_pool.top_level.id
  cidr         = module.intent.aws_allocation_cidr # never the whole hybrid parent
}

resource "aws_vpc_ipam_pool" "regional" {
  address_family      = "ipv4"
  ipam_scope_id       = aws_vpc_ipam.hybrid.private_default_scope_id
  source_ipam_pool_id = aws_vpc_ipam_pool.top_level.id
  locale              = data.aws_region.current.name
  description         = "Regional private address pool for ${data.aws_region.current.name} governed by NetBox intent."

  allocation_default_netmask_length = var.vpc_netmask
  allocation_min_netmask_length     = var.vpc_netmask
  allocation_max_netmask_length     = 28

  tags = { Name = "pdc-ipam-${local.region_code}-private" }

  depends_on = [aws_vpc_ipam_pool_cidr.top_level]
}

resource "aws_vpc_ipam_pool_cidr" "regional" {
  ipam_pool_id   = aws_vpc_ipam_pool.regional.id
  netmask_length = var.regional_pool_netmask
}

# VPCs get their CIDR FROM IPAM - the API-driven equivalent of NetBox
# next-available allocation (T01/T02) on the cloud side.
resource "aws_vpc" "test" {
  count               = var.test_vpc_count
  ipv4_ipam_pool_id   = aws_vpc_ipam_pool.regional.id
  ipv4_netmask_length = var.vpc_netmask

  tags = { Name = "ipam-poc-vpc-${count.index + 1}" }

  depends_on = [aws_vpc_ipam_pool_cidr.regional]
}
