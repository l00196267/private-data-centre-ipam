# Stage 18G - root-module tests with a MOCKED AWS provider: no credentials, no API call, no state, nothing created.
# They prove that the CIDR Terraform would hand to AWS VPC IPAM is the validated NetBox child, never the whole parent.

mock_provider "aws" {
  mock_data "aws_region" {
    defaults = {
      name = "eu-west-1"
    }
  }
}

run "committed_intent_drives_top_level_pool" {
  command = plan

  assert {
    condition     = aws_vpc_ipam_pool_cidr.top_level.cidr == "10.100.0.0/20"
    error_message = "top-level pool must receive the validated AWS child from the NetBox intent"
  }
  assert {
    condition     = aws_vpc_ipam_pool_cidr.top_level.cidr != output.netbox_intent.hybrid_parent
    error_message = "the whole hybrid reservation must never be delegated to AWS"
  }
  assert {
    condition     = output.netbox_intent.region == "eu-west-1" && aws_vpc_ipam_pool.regional.allocation_default_netmask_length == 24
    error_message = "region and allocation sizes must follow the intent and the bounded defaults"
  }
  assert {
    condition     = length(aws_vpc.test) == 2
    error_message = "bounded design: two empty test VPCs (18H)"
  }
}

run "regional_pool_larger_than_child_rejected" {
  command = plan
  variables {
    regional_pool_netmask = 18
  }
  expect_failures = [var.regional_pool_netmask]
}

run "vpc_netmask_not_inside_regional_pool_rejected" {
  command = plan
  variables {
    vpc_netmask = 20
  }
  expect_failures = [var.vpc_netmask]
}

run "unbounded_vpc_count_rejected" {
  command = plan
  variables {
    test_vpc_count = 10
  }
  expect_failures = [var.test_vpc_count]
}
