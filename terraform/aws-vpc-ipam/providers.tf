# Credentials come from the local AWS CLI login (profile / SSO session).
# Nothing secret is stored in this repository.
provider "aws" {
  region  = module.intent.region # from the validated NetBox intent
  profile = var.aws_profile != "" ? var.aws_profile : null

  # Stage 18H-A11: generic academic tags only (no proprietary terminology).
  default_tags {
    tags = local.academic_tags
  }
}
