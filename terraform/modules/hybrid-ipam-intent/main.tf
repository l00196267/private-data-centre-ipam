# Typed, normalised view of the validated intent. No resources: this module never creates anything.
locals {
  parent_cidr = var.intent.hybrid_parent.prefix
  child_cidr  = var.intent.aws_allocation.cidr

  tags = {
    SourceOfTruth   = "netbox"
    NetBoxPrefixId  = tostring(var.intent.hybrid_parent.netbox_id)
    HybridParent    = local.parent_cidr
    ChangeReference = var.intent.change_reference
    Environment     = var.intent.environment
    Owner           = trimspace(replace(var.intent.owner, "/[^A-Za-z0-9 +=._:/@-]/", ""))
    IntentHash      = substr(var.intent.source_state_fingerprint, 0, 16)
  }
}
