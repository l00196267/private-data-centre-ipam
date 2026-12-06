# Stage 18G (+18H-A reservation gate) - contract tests for the provider-less intent module (plan only; no provider, no cloud, no state).
# `base` mirrors a valid exporter output; each run changes ONE thing and expects the matching validation to fail.

variables {
  base = {
    contract                 = "hybrid-ipam-intent/v1"
    schema_version           = 1
    source                   = "netbox"
    environment              = "simulated_lab"
    purpose                  = "hybrid-cloud-ipam"
    owner                    = "Network Engineering (simulated owner role)"
    change_reference         = "CHG-18H-A-AWS-IPAM-RESERVATION"
    source_state_fingerprint = "3bc492b442515ac74720df68cb954b2e68346a8c96511d93ffc001af30d0c38c"
    hybrid_parent            = { prefix = "10.100.0.0/16", netbox_id = 7, status = "reserved", role = "hybrid", vrf = null }
    aws_allocation           = { cidr = "10.100.0.0/20", prefix_length = 20, region = "eu-west-1", selection_policy = "lowest-aligned-free", recorded_in_netbox = true, netbox_id = 90, netbox_state = "reserved", aws_state = "not_provisioned" }
    validation               = { result = "PASS", checks_passed = 21, checks_total = 21, overlap_free = true, validator = "05-automation/69-stage18g-hybrid-intent-export.py" }
  }
}

run "valid_hybrid_intent" {
  command = plan
  variables {
    intent = var.base
  }
  assert {
    condition     = output.aws_allocation_cidr == "10.100.0.0/20" && output.hybrid_parent_cidr == "10.100.0.0/16"
    error_message = "valid intent must expose the validated child and the parent"
  }
  assert {
    condition     = output.aws_allocation_cidr != output.hybrid_parent_cidr
    error_message = "the whole hybrid parent must never be the AWS allocation"
  }
  assert {
    condition     = output.tags.SourceOfTruth == "netbox" && output.tags.NetBoxPrefixId == "7" && output.tags.Owner == "Network Engineering simulated owner role"
    error_message = "traceability tags must carry NetBox metadata and an AWS-safe owner"
  }
}

run "invalid_parent_status" {
  command = plan
  variables {
    intent = merge(var.base, { hybrid_parent = merge(var.base.hybrid_parent, { status = "active" }) })
  }
  expect_failures = [var.intent]
}

run "invalid_parent_cidr" {
  command = plan
  variables {
    intent = merge(var.base, { hybrid_parent = merge(var.base.hybrid_parent, { prefix = "10.100.0.1/16" }) })
  }
  expect_failures = [var.intent]
}

run "child_outside_parent" {
  command = plan
  variables {
    intent = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { cidr = "10.101.0.0/20" }) })
  }
  expect_failures = [var.intent]
}

run "child_equal_to_parent" {
  command = plan
  variables {
    intent = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { cidr = "10.100.0.0/16", prefix_length = 16 }) })
  }
  expect_failures = [var.intent]
}

run "overlap_not_validated" {
  command = plan
  variables {
    intent = merge(var.base, { validation = merge(var.base.validation, { overlap_free = false, result = "FAIL", checks_passed = 14 }) })
  }
  expect_failures = [var.intent]
}

run "missing_owner" {
  command = plan
  variables {
    intent = merge(var.base, { owner = null })
  }
  expect_failures = [var.intent]
}

run "missing_environment" {
  command = plan
  variables {
    intent = merge(var.base, { environment = null })
  }
  expect_failures = [var.intent]
}

run "wrong_environment" {
  command = plan
  variables {
    intent = merge(var.base, { environment = "production" })
  }
  expect_failures = [var.intent]
}

run "missing_purpose" {
  command = plan
  variables {
    intent = merge(var.base, { purpose = "" })
  }
  expect_failures = [var.intent]
}

run "missing_source_of_truth_metadata" {
  command = plan
  variables {
    intent = merge(var.base, { source = "spreadsheet", source_state_fingerprint = null })
  }
  expect_failures = [var.intent]
}

run "invalid_cidr" {
  command = plan
  variables {
    intent = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { cidr = "10.100.0.0/33" }) })
  }
  expect_failures = [var.intent]
}

run "wrong_prefix_length" {
  command = plan
  variables {
    intent = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { cidr = "10.100.0.0/25", prefix_length = 25 }) })
  }
  expect_failures = [var.intent]
}

run "prefix_length_mismatch" {
  command = plan
  variables {
    intent = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { prefix_length = 22 }) })
  }
  expect_failures = [var.intent]
}

run "unsupported_region" {
  command = plan
  variables {
    intent = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { region = "us-east-1" }) })
  }
  expect_failures = [var.intent]
}

run "unsupported_contract_version" {
  command = plan
  variables {
    intent = merge(var.base, { schema_version = 2 })
  }
  expect_failures = [var.intent]
}

# ---- Stage 18H-A lifecycle gate: NetBox reservation before AWS consumption
run "reservation_required_and_present" {
  command = plan
  variables {
    intent                     = var.base
    require_netbox_reservation = true
  }
  assert {
    condition     = output.netbox_reservation.netbox_state == "reserved" && output.netbox_reservation.netbox_id == 90 && output.netbox_reservation.aws_state == "not_provisioned"
    error_message = "approved NetBox reservation must be exposed"
  }
}

run "reservation_required_but_candidate_rejected" {
  command = plan
  variables {
    intent                     = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { recorded_in_netbox = false, netbox_id = null, netbox_state = "candidate" }) })
    require_netbox_reservation = true
  }
  expect_failures = [var.intent]
}

run "candidate_accepted_when_reservation_not_required" {
  command = plan
  variables {
    intent = merge(var.base, { aws_allocation = merge(var.base.aws_allocation, { recorded_in_netbox = false, netbox_id = null, netbox_state = "candidate" }) })
  }
  assert {
    condition     = output.netbox_reservation.recorded_in_netbox == false
    error_message = "18G candidate contract remains valid for the provider-less module"
  }
}
