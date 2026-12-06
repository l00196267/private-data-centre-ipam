# Input = terraform/intent/hybrid-ipam-intent.json (decoded), produced ONLY by the read-only NetBox exporter
# 05-automation/69-stage18g-hybrid-intent-export.py. Terraform re-validates the contract (defence in depth); overlap with
# the rest of the private data centre is proven by the exporter, which sees the complete NetBox state.
# Attributes are optional() so that a MISSING field reaches the validation rules (clear error) instead of a type error.

variable "intent" {
  description = "Decoded hybrid IPAM intent (contract hybrid-ipam-intent/v1)."
  type = object({
    contract                 = optional(string)
    schema_version           = optional(number)
    source                   = optional(string)
    environment              = optional(string)
    purpose                  = optional(string)
    owner                    = optional(string)
    change_reference         = optional(string)
    source_state_fingerprint = optional(string)
    hybrid_parent = optional(object({
      prefix    = optional(string)
      netbox_id = optional(number)
      status    = optional(string)
      role      = optional(string)
      vrf       = optional(string)
    }), {})
    aws_allocation = optional(object({
      cidr               = optional(string)
      prefix_length      = optional(number)
      region             = optional(string)
      selection_policy   = optional(string)
      recorded_in_netbox = optional(bool)
    }), {})
    validation = optional(object({
      result        = optional(string)
      checks_passed = optional(number)
      checks_total  = optional(number)
      overlap_free  = optional(bool)
      validator     = optional(string)
    }), {})
  })

  validation {
    condition     = try(var.intent.contract == "hybrid-ipam-intent/v1" && var.intent.schema_version == 1, false)
    error_message = "Unsupported contract: expected hybrid-ipam-intent/v1, schema_version 1."
  }

  validation {
    condition     = try(var.intent.source == "netbox" && can(regex("^[0-9a-f]{64}$", var.intent.source_state_fingerprint)), false)
    error_message = "Missing source-of-truth metadata: source must be 'netbox' with a sha256 source_state_fingerprint."
  }

  validation {
    condition     = try(contains(var.allowed_environments, var.intent.environment), false)
    error_message = "Missing or unsupported environment."
  }

  validation {
    condition     = try(length(trimspace(var.intent.owner)) > 0, false)
    error_message = "Missing owner."
  }

  validation {
    condition     = try(var.intent.purpose == "hybrid-cloud-ipam", false)
    error_message = "Missing or wrong purpose (expected hybrid-cloud-ipam)."
  }

  validation {
    condition     = try(can(regex("^CHG-", var.intent.change_reference)), false)
    error_message = "Missing change_reference (CHG-...)."
  }

  validation {
    condition = try(
      can(cidrnetmask(var.intent.hybrid_parent.prefix)) &&
      cidrhost(var.intent.hybrid_parent.prefix, 0) == split("/", var.intent.hybrid_parent.prefix)[0] &&
      var.intent.hybrid_parent.status == "reserved" && var.intent.hybrid_parent.role == "hybrid" &&
      var.intent.hybrid_parent.netbox_id >= 1,
    false)
    error_message = "Invalid hybrid parent: needs a canonical IPv4 CIDR, status reserved, role hybrid and a NetBox id."
  }

  validation {
    condition = try(
      can(cidrnetmask(var.intent.aws_allocation.cidr)) &&
      cidrhost(var.intent.aws_allocation.cidr, 0) == split("/", var.intent.aws_allocation.cidr)[0],
    false)
    error_message = "Invalid AWS allocation CIDR (must be a canonical IPv4 network)."
  }

  validation {
    condition = try(
      tonumber(split("/", var.intent.aws_allocation.cidr)[1]) == var.intent.aws_allocation.prefix_length &&
      var.intent.aws_allocation.prefix_length >= var.min_child_prefix_length &&
      var.intent.aws_allocation.prefix_length <= var.max_child_prefix_length,
    false)
    error_message = "Wrong prefix length: the AWS child must be /17-/24 by default and match aws_allocation.prefix_length."
  }

  validation {
    condition = try(
      var.intent.aws_allocation.prefix_length > tonumber(split("/", var.intent.hybrid_parent.prefix)[1]) &&
      cidrhost(format("%s/%s", split("/", var.intent.aws_allocation.cidr)[0], split("/", var.intent.hybrid_parent.prefix)[1]), 0)
      == split("/", var.intent.hybrid_parent.prefix)[0],
    false)
    error_message = "AWS child is outside the hybrid parent or equal to it (the whole hybrid reservation is never delegated)."
  }

  validation {
    condition     = try(contains(var.allowed_regions, var.intent.aws_allocation.region), false)
    error_message = "Unsupported region."
  }

  validation {
    condition = try(
      var.intent.validation.result == "PASS" && var.intent.validation.overlap_free == true &&
      var.intent.validation.checks_total > 0 && var.intent.validation.checks_passed == var.intent.validation.checks_total,
    false)
    error_message = "Intent was not validated against NetBox (result PASS, overlap_free and all checks passed are required)."
  }
}

variable "allowed_environments" {
  description = "Environments this foundation accepts."
  type        = list(string)
  default     = ["simulated_lab"]
}

variable "allowed_regions" {
  description = "AWS regions approved for the hybrid allocation."
  type        = list(string)
  default     = ["eu-west-1"]
}

variable "min_child_prefix_length" {
  description = "Largest AWS child allowed (shortest prefix)."
  type        = number
  default     = 17
}

variable "max_child_prefix_length" {
  description = "Smallest AWS child allowed (longest prefix)."
  type        = number
  default     = 24
}
