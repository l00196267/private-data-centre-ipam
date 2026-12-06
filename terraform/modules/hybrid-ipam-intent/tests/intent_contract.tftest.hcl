# Stage 18G - contract tests for the provider-less intent module (plan only; no provider, no cloud, no state).
# `base` mirrors a valid exporter output; each run changes ONE thing and expects the matching validation to fail.

variables {
  base = {
    contract                 = "hybrid-ipam-intent/v1"
    schema_version           = 1
    source                   = "netbox"
    environment              = "simulated_lab"
    purpose                  = "hybrid-cloud-ipam"
    owner                    = "Network Engineering (simulated owner role)"
    change_reference         = "CHG-18G-1-HYBRID-INTENT"
    source_state_fingerprint = "ad69369e59946f88b84021b3ecb935f9762607eabbc0041b275ac5fcaf4e5890"
    hybrid_parent            = { prefix = "10.100.0.0/16", netbox_id = 7, status = "reserved", role = "hybrid", vrf = null }
    aws_allocation           = { cidr = "10.100.0.0/20", prefix_length = 20, region = "eu-west-1", selection_policy = "lowest-aligned-free", recorded_in_netbox = false }
    validation               = { result = "PASS", checks_passed = 15, checks_total = 15, overlap_free = true, validator = "05-automation/69-stage18g-hybrid-intent-export.py" }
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
