# Stage 18G / 18H-A - root-module tests with a MOCKED AWS provider: no credentials, no API call, no state, nothing created.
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
    condition     = length(aws_vpc.test) == 0
    error_message = "bounded design: 0 VPCs by default (18H-A4)"
  }
  assert {
    condition     = module.intent.netbox_reservation.netbox_state == "reserved" && module.intent.netbox_reservation.recorded_in_netbox
    error_message = "AWS consumes only the approved NetBox reservation"
  }
  assert {
    condition = local.academic_tags == {
      Project       = "Private-Data-Centre-IPAM", Environment = "simulated-lab", ManagedBy = "Terraform",
      SourceOfTruth = "NetBox", Purpose = "hybrid-ipam-research", Stage = "18H"
    }
    error_message = "only the generic academic tags are applied"
  }
  assert {
    condition     = aws_vpc_ipam.hybrid.tier == "advanced"
    error_message = "private IPv4 management requires the IPAM Advanced tier"
  }
  assert {
    condition = (aws_vpc_ipam.hybrid.tags["Name"] == "pdc-ipam-euw1" &&
      aws_vpc_ipam_pool.top_level.tags["Name"] == "pdc-ipam-top-private" &&
    aws_vpc_ipam_pool.regional.tags["Name"] == "pdc-ipam-euw1-private")
    error_message = "Stage 18J-B0: project resources carry the generic pdc-* Name tags"
  }
  assert {
    condition     = length(setsubtract(keys(aws_vpc_ipam_pool.regional.tags), ["Name"])) == 0
    error_message = "resource tags hold only the Name; the generic governance tags stay in the provider default_tags"
  }
}

run "single_empty_vpc_allowed" {
  command = plan
  variables {
    test_vpc_count = 1
  }
  assert {
    condition     = length(aws_vpc.test) == 1 && aws_vpc.test[0].ipv4_netmask_length == 24
    error_message = "at most one empty IPAM-allocated /24 VPC"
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

run "two_vpc_design_rejected" {
  command = plan
  variables {
    test_vpc_count = 2
  }
  expect_failures = [var.test_vpc_count]
}
