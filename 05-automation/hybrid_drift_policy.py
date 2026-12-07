"""
Stage 18I-0B - explicit drift-normalisation policy for Terraform plans and NetBox / Terraform / AWS comparisons.

Background (Stage 18H-B). The first post-apply plan analysis
(07-testing/raw/stage18h/18h-b-postapply-plan-analysis-20261206T093322Z.json) stopped on `resource_drift` although
Terraform planned no action: on read the AWS provider represented three unset maps as `{}` instead of `null`:

    aws_vpc_ipam.hybrid            tags                       null -> {}
    aws_vpc_ipam_pool.top_level    allocation_resource_tags   null -> {}
    aws_vpc_ipam_pool.regional     allocation_resource_tags   null -> {}

That STOP was correct fail-closed behaviour: an unclassified difference must stop the pipeline until it is understood.
The 18H-B re-analysis (…T093353Z.json) treated "both sides empty" as benign for ANY attribute, which is broader than the
evidence. This module replaces that rule with an explicit allowlist, limited to the attributes actually observed:

    SEMANTIC_EMPTY_MAP_ATTRIBUTES = {"tags", "allocation_resource_tags"}

`null` and `{}` are treated as equivalent ONLY for those attributes, ONLY when both values are semantically empty maps,
and ONLY when Terraform plans no action for the resource. Everything else - any other attribute, any value that
appears, disappears or changes, any planned action - is MATERIAL_DRIFT. `tags_all` is deliberately NOT allowlisted: it was
not observed to drift and it carries the provider default tags, so a change there is a real tag change.
"""

SEMANTIC_EMPTY_MAP_ATTRIBUTES = frozenset({"tags", "allocation_resource_tags"})
OBSERVED_IN = "07-testing/raw/stage18h/18h-b-postapply-plan-analysis-20261206T093322Z.json"

NO_DIFFERENCE = "NO_DIFFERENCE"
BENIGN = "BENIGN_PROVIDER_NORMALISATION"
MATERIAL = "MATERIAL_DRIFT"
NO_ACTION = ([], ["no-op"])


def _empty_map(v):
    return v is None or (isinstance(v, dict) and not v)


def classify_attribute(name, before, after, planned_actions=()):
    """Classify one attribute difference. `planned_actions` are Terraform's planned actions for the resource."""
    if before == after:
        return NO_DIFFERENCE
    if name in SEMANTIC_EMPTY_MAP_ATTRIBUTES and _empty_map(before) and _empty_map(after) \
            and list(planned_actions) in NO_ACTION:
        return BENIGN
    return MATERIAL


def semantically_equal(name, a, b):
    """Equality used when comparing Terraform state with live AWS (no plan involved: no action is implied)."""
    return classify_attribute(name, a, b, []) != MATERIAL


def classify_drift_entry(entry, planned_actions):
    """Classify one `resource_drift` entry of `terraform show -json <plan>`.

    planned_actions: the actions Terraform plans for the same address in `resource_changes`; None if the address has no
    planned change entry (unknown -> strict)."""
    before = entry["change"].get("before")
    after = entry["change"].get("after")
    acts = planned_actions if planned_actions is not None else ["unknown"]
    if not isinstance(before, dict) or not isinstance(after, dict):      # object created / removed outside Terraform
        return {"address": entry["address"], "attributes": {"<object>": MATERIAL}, "classification": MATERIAL,
                "planned_actions": acts}
    attrs = {k: classify_attribute(k, before.get(k), after.get(k), acts)
             for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)}
    verdict = MATERIAL if MATERIAL in attrs.values() else (BENIGN if attrs else NO_DIFFERENCE)
    return {"address": entry["address"], "attributes": attrs, "classification": verdict, "planned_actions": acts}


def classify_plan_drift(plan):
    """Classify every `resource_drift` entry of a plan JSON against its planned actions."""
    planned = {rc["address"]: rc["change"]["actions"] for rc in plan.get("resource_changes", [])}
    return [classify_drift_entry(d, planned.get(d["address"])) for d in plan.get("resource_drift", [])]
