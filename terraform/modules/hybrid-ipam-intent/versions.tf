# Provider-less module: validates the NetBox -> Terraform intent contract and exposes typed values.
# Cross-variable references inside validation blocks need Terraform >= 1.9.
terraform {
  required_version = ">= 1.9.0, < 2.0.0"
}
