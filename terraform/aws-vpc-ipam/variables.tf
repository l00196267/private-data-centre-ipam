variable "aws_profile" {
  description = "Optional AWS CLI profile name. Empty = default credential chain."
  type        = string
  default     = ""
}

# Stage 18G: the CIDR handed to AWS comes ONLY from the validated NetBox intent (contract hybrid-ipam-intent/v1),
# produced by the read-only exporter 05-automation/69-stage18g-hybrid-intent-export.py. The region comes from it too.
# (Replaces the former `hybrid_cloud_cidr` variable, which delegated the WHOLE 10.100.0.0/16 reservation to AWS.)
variable "intent_file" {
  description = "Path of the validated NetBox -> Terraform intent file."
  type        = string
  default     = "../intent/hybrid-ipam-intent.json"
}

variable "regional_pool_netmask" {
  description = "Size of the regional pool carved from the AWS child allocation (not from the whole hybrid block)."
  type        = number
  default     = 20

  validation {
    condition     = var.regional_pool_netmask >= local.intent.aws_allocation.prefix_length && var.regional_pool_netmask <= 24
    error_message = "regional_pool_netmask must fit inside the validated AWS child allocation (and be /24 or larger)."
  }
}

variable "vpc_netmask" {
  description = "Netmask requested for each VPC allocation from the regional pool."
  type        = number
  default     = 24

  validation {
    condition     = var.vpc_netmask > var.regional_pool_netmask && var.vpc_netmask <= 28
    error_message = "vpc_netmask must be smaller than the regional pool and no smaller than /28."
  }
}

variable "test_vpc_count" {
  description = "Number of empty test VPCs to allocate (bounded PoC; no subnets, no NAT, no instances)."
  type        = number
  default     = 2

  validation {
    condition     = var.test_vpc_count >= 1 && var.test_vpc_count <= 3
    error_message = "Keep the PoC bounded: 1-3 test VPCs."
  }
}
