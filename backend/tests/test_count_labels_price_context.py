"""Count display names must not turn a separate quantity row into price terms."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from backend.app.agent.dynamic import review_plan
from backend.app.criteria.models import ChecklistDefinition
from backend.app.evidence.repository import digest
from backend.tests.test_bound_enum_headers import checks, verify
from backend.tests.test_money_sources import sample


def price_count_sample(name="箱数", label="采购数量", value="12箱", *, repeated=False, unit="箱"):
    extra = [("A7", "不含税单价"), ("B7", "25.00"), ("C7", "元/箱")] if repeated else []
    built, body = sample(extra=[*extra, ("A10", label), ("B10", value)])
    definition, repo, frozen = built
    data = definition.model_dump(mode="json")
    data["criteria"].append({"criterion_id": "count", "item_id": "sample", "name": name,
        "rule": {"type": "numeric", "operator": "eq", "value": "12", "unit": unit},
        "source": {"kind": "user_defined", "reason": "买方明确确认采购数量"}})
    definition = ChecklistDefinition.model_validate(data)
    frozen = deepcopy(frozen)
    frozen["payload"]["checklist_digest"] = digest(definition.model_dump(mode="json"))
    frozen["digest"] = digest(frozen["payload"])
    return (definition, repo, frozen), body


@pytest.mark.parametrize("name", ["数量", "采购数量", "箱数", "样品箱数"])
@pytest.mark.parametrize("label", ["数量", "采购数量", "箱数"])
def test_v20_uses_same_finite_count_interpretation_in_price_context(name, label):
    built, body = price_count_sample(name, label)
    fact = verify(built, body, "dynamic-rules-v20")
    assert fact["price_scope_state"] == "resolved" and not fact["price_sources"]
    assert checks(built, [fact], "dynamic-rules-v20")[0]["business_status"] == "满足"


@pytest.mark.parametrize("label,value", [("库存数量", "12箱"), ("预计采购数量", "12箱"),
    ("采购数量", "12台"), ("采购数量", "12箱，价格另议"), ("采购数量", "至少12箱，满量优惠")])
def test_v20_cannot_ignore_foreign_roles_units_or_price_qualifiers(label, value):
    built, body = price_count_sample(label=label, value=value)
    fact = verify(built, body, "dynamic-rules-v20")
    assert fact["price_scope_state"] == "unclear" and fact["price_sources"]
    assert checks(built, [fact], "dynamic-rules-v20")[0]["business_status"] == "待人工确认"


def test_v20_repeated_equal_prices_keep_the_same_count_context_interpretation():
    built, body = price_count_sample(repeated=True)
    fact = verify(built, body, "dynamic-rules-v20")
    assert fact["price_scope_state"] == "resolved"
    assert checks(built, [fact], "dynamic-rules-v20")[0]["business_status"] == "满足"


def test_v20_keeps_the_existing_basic_count_unit_support():
    built, body = price_count_sample(name="把数", value="12把", unit="把")
    fact = verify(built, body, "dynamic-rules-v20")
    assert fact["price_scope_state"] == "resolved"


def frozen_identity(name, version):
    built, body = price_count_sample(name)
    fact = verify(built, body, version)
    plan, _ = review_plan(built[1], built[0], rule_version=version, item_bindings=built[2])
    return digest({"fact": fact, "checks": checks(built, [fact], version),
                   "manifest": [entry for _, _, entry in plan["A"]]})


def test_v18_and_v19_original_price_context_identities_stay_frozen():
    path = Path(__file__).resolve().parents[2] / "evals/cases/count-price-context-old-identities.json"
    for row in json.loads(path.read_text(encoding="utf-8")):
        assert frozen_identity(row["name"], row["version"]) == row["identity"]
