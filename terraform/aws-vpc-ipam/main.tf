# Bounded AWS VPC IPAM design - interface prepared in Stage 18G, NOT applied (apply belongs to Stage 18H and needs review).
#
#   NetBox (private DC source of truth)
#     10.100.0.0/16  status=reserved role=hybrid          (stays in NetBox; never delegated as a whole)
#       -> AWS child selected by the read-only exporter    (validated, overlap-free; module.intent.aws_allocation_cidr)
#   AWS VPC IPAM (Advanced tier - private IPv4 pools are not in Free tier)
#     top-level pool   = AWS child                         (private scope, locale = none)
#     regional pool    /regional_pool_netmask from it      (locale = intent region)
#     VPC allocations  /24 each, chosen by IPAM            (no hand-picked CIDRs)
#
# Cost (18H): Advanced tier bills per ACTIVE IP managed per hour. The PoC VPCs are empty (no ENIs = no active IPs), but
# IPAM discovery also counts active IPs of existing VPCs in the operating region. Destroy after evidence capture.

data "aws_region" "current" {}

resource "aws_vpc_ipam" "hybrid" {
  description = "Hybrid IPAM PoC - delegated block from private DC NetBox"
  tier        = "advanced"

  operating_regions {
    region_name = data.aws_region.current.name
  }
}

resource "aws_vpc_ipam_pool" "top_level" {
  address_family = "ipv4"
  ipam_scope_id  = aws_vpc_ipam.hybrid.private_default_scope_id
  description    = "Top-level pool = validated AWS child of the NetBox hybrid reservation"

  tags = { Name = "ipam-top-hybrid-cloud" }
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
  description         = "Regional pool for ${data.aws_region.current.name}"

  allocation_default_netmask_length = var.vpc_netmask
  allocation_min_netmask_length     = var.vpc_netmask
  allocation_max_netmask_length     = 28

  tags = { Name = "ipam-regional-${data.aws_region.current.name}" }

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
