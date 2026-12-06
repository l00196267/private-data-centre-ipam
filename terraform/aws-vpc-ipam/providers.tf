# Credentials come from the local AWS CLI login (profile / SSO session).
# Nothing secret is stored in this repository.
provider "aws" {
  region  = module.intent.region # from the validated NetBox intent
  profile = var.aws_profile != "" ? var.aws_profile : null

  default_tags {
    tags = merge(module.intent.tags, {
      Project   = "Private-Data-Centre-IPAM"
      Purpose   = "ATU placement - hybrid IPAM proof of concept"
      ManagedBy = "Terraform"
    })
  }
}
