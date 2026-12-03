"""A confirmed count metric has one interpretation across extraction/comparison."""

import json
from pathlib import Path

import pytest

from backend.app.agent.dynamic import review_plan
from backend.app.criteria.facts import BINDING_RULE_VERSION
from backend.app.evidence.repository import digest
from backend.tests.test_bound_enum_headers import candidate, checks, source, verify

V19 = "dynamic-rules-v19"
COUNT_RULE = {"type": "numeric", "operator": "gte", "value": "20", "unit": "箱"}


@pytest.mark.parametrize("name", ["数量", "采购数量", "箱数"])
@pytest.mark.parametrize("label", ["数量", "采购数量", "箱数"])
@pytest.mark.parametrize("version", [V19, BINDING_RULE_VERSION])
def test_confirmed_quantity_family_uses_unit_and_explicit_original_label(name, label, version):
    sample = source(name, COUNT_RULE, [("B6", f"样品 {label}30箱")])
    fact = verify(sample, candidate(sample[1], "30", "箱"), version)
    assert fact["ambiguous"] is False
    assert checks(sample, [fact], version)[0]["business_status"] == "满足"


@pytest.mark.parametrize("original", ["样品 库存数量30箱", "样品 预计数量30箱", "样品 数量不足30箱", "样品 数量30箱，仅供参考"])
@pytest.mark.parametrize("version", [V19, BINDING_RULE_VERSION])
def test_quantity_alias_cannot_erase_business_role_or_qualifier(original, version):
    sample = source("箱数", COUNT_RULE, [("B6", original)])
    try:
        fact = verify(sample, candidate(sample[1], "30", "箱"), version)
    except ValueError as exc:
        assert str(exc) in {"fact_criterion", "fact_value"}
    else:
        assert checks(sample, [fact], version)[0]["business_status"] != "满足"


def test_v18_fact_check_and_manifest_identities_remain_frozen():
    cases = json.loads((Path(__file__).resolve().parents[2] / "evals/cases/numeric-display-v18-identities.json").read_text(encoding="utf-8"))
    for row in cases:
        sample = source(row["name"], row["rule"], [("B6", row["text"])])
        fact = verify(sample, candidate(sample[1], row["value"], row["unit"]), "dynamic-rules-v18")
        plan, _ = review_plan(sample[1], sample[0], rule_version="dynamic-rules-v18", item_bindings=sample[2])
        assert digest({"fact": fact, "checks": checks(sample, [fact], "dynamic-rules-v18"),
                       "manifest": [x[2] for x in plan["A"]]}) == row["identity"]
