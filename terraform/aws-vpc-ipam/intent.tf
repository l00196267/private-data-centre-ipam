# NetBox owns address intent; Terraform consumes the validated contract and never becomes a competing IPAM.
locals {
  intent = jsondecode(file(var.intent_file))

  academic_tags = {
    Project       = "Private-Data-Centre-IPAM"
    Environment   = replace(module.intent.environment, "_", "-") # simulated_lab -> simulated-lab
    ManagedBy     = "Terraform"
    SourceOfTruth = "NetBox"
    Purpose       = "hybrid-ipam-research"
    Stage         = "18H"
  }
}

module "intent" {
  source = "../modules/hybrid-ipam-intent"
  intent = local.intent

  # Stage 18H-A: AWS consumes only a child that NetBox has already reserved (no "AWS first, NetBox later").
  require_netbox_reservation = true
}
