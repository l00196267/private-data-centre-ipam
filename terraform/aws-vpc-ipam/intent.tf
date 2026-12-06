# NetBox owns address intent; Terraform consumes the validated contract and never becomes a competing IPAM.
locals {
  intent = jsondecode(file(var.intent_file))
}

module "intent" {
  source = "../modules/hybrid-ipam-intent"
  intent = local.intent
}
