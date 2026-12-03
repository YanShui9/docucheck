"""Unknown source relationships enter manual review without invented bases."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from backend.app.agent.diagnostics import safe_trace_events
from backend.app.agent.dynamic import (
    DynamicAgent,
    _source_repair_fact,
    render_review,
    review_plan,
)
from backend.app.agent.policy import Budget
from backend.app.criteria.facts import (
    BINDING_RULE_VERSION,
    evaluate_checklist,
    fact_source_refs,
    revalidate_fact,
)
from backend.app.criteria.item_bindings import review_bindings
from backend.app.evidence.repository import digest
from backend.tests.test_bound_source_context import candidate, sample, status, verify
from backend.tests.test_dynamic_agent import call


@pytest.mark.parametrize("complete", [True, False])
def test_quantity_unit_guidance_matches_verified_result_without_claiming_missing_boxes(complete):
    built = sample(unit="千克")
    fact = verify(built, candidate(built, "quantity", ["C2", "D2"], unit="千克"))
    checks = evaluate_checklist(built[0], [fact], {"A": complete}, snapshot_id=built[1].snapshot_id,
        rule_version=BINDING_RULE_VERSION, item_coverage={"A": {"apple": complete}}, item_bindings=built[2])
    check = next(c for c in checks if c["criterion_id"] == "quantity")
    before = deepcopy(check)
    answer = render_review([check], complete=complete, repo=built[1])
    assert check == before
    if complete:
        assert check["reason_code"] == "unit_basis_mismatch"
        assert "计量单位与采购要求不一致" in answer
        assert "核对数值和单位" in answer and "换算" in answer
        assert "未列箱数" not in answer and "没有箱数" not in answer
    else:
        assert check["reason_code"] == "coverage_incomplete"
        assert "处理未完成" in answer and "计量单位与采购要求不一致" not in answer


def test_unconfirmed_item_name_tells_the_user_which_correspondence_to_clarify():
    built = sample(quantity_text="苹果 30 箱，每箱 6 千克。")
    fact = verify(built, candidate(built, "quantity", text_index=1))
    checks = evaluate_checklist(built[0], [fact], {"A": True}, snapshot_id=built[1].snapshot_id,
        rule_version=BINDING_RULE_VERSION, item_coverage={"A": {"apple": True}}, item_bindings=built[2])
    check = next(c for c in checks if c["criterion_id"] == "quantity")
    before = deepcopy(check)
    answer = render_review([check], complete=True, repo=built[1])
    assert check["reason_code"] == "item_model_unclear" and check == before
    assert "采购品目或型号的对应关系尚未明确" in answer
    assert "核对原文称呼和资料归属" in answer and "向供应商澄清" in answer
    assert "计量单位与采购要求不一致" not in answer and "不合适" not in answer


def test_bare_labelled_price_keeps_its_currency_and_price_unit_unknown():
    built = sample()
    fact = verify(built, candidate(built, "price", ["E2", "F2"], value="48", unit=""))
    assert fact["value"] == "48" and fact["unit"] == ""
    assert fact["currency"] is None and fact["per_unit"] is None
    assert fact["ambiguous"] and status(built, fact) == "待人工确认"
    refs = {b.cell: b.evidence_id for b in built[1].blocks if b.document_id == "table"}
    assert {refs["E1"], refs["B2"], refs["G2"]} <= set(fact_source_refs(fact))
    assert fact["quote"] == "48 不含税；另有税务补充"
    assert revalidate_fact(fact, built[0], built[1], "A", rule_version="dynamic-rules-v22", item_bindings=built[2]) == fact


@pytest.mark.parametrize("field,value,code", [
    ("unit", "元/箱", "fact_unit"), ("currency", "CNY", "fact_currency"),
    ("per_unit", "箱", "fact_per_unit"),
])
def test_a_model_cannot_fill_missing_price_bases_from_the_buyer(field, value, code):
    built = sample()
    body = candidate(built, "price", ["E2", "F2"], value="48", unit="") | {field: value}
    with pytest.raises(ValueError, match=code):
        verify(built, body)


def test_invoice_tax_and_quote_tax_words_alone_do_not_prove_one_price_conflict():
    built = sample(note="不含税；发票说明含税")
    fact = verify(built, candidate(built, "price", ["E2", "F2"], value="48", unit=""))
    assert not fact["tax_conflict"] and status(built, fact) == "待人工确认"


def test_a_supplier_field_cannot_become_a_price_label_in_a_bare_price_quote():
    built = sample(vendor_text="单价", note="不含税；发票写单价含税")
    fact = verify(built, candidate(built, "price", ["A2", "E2", "F2"], value="48", unit=""))
    assert fact["ambiguous"] and fact["currency"] is None and fact["per_unit"] is None
    assert not fact["tax_conflict"] and status(built, fact) == "待人工确认"


@pytest.mark.parametrize("source", ["苹果 30 箱，每箱 6 千克。", "库存 30 箱，不代表本次供货。",
    "上次苹果 30 箱。", "若下单则供应 30 箱。"])
def test_same_value_and_unit_only_corroborate_a_manual_candidate(source):
    built = sample(quantity_text=source)
    body = candidate(built, "quantity", text_index=1)
    fact = verify(built, body)
    assert fact["quote"] == source and fact["ambiguous"] and not fact["applicable"]
    assert status(built, fact) == "待人工确认"
    refs = {b.cell: b.evidence_id for b in built[1].blocks if b.document_id == "table"}
    assert {refs["C1"], refs["D1"], refs["C2"], refs["D2"], refs["B2"], refs["G2"]} <= set(fact_source_refs(fact))


def test_an_explicit_missing_box_count_does_not_hide_the_actual_mass_statement():
    source = "苹果 30 千克，按总重量交付；未列箱数。"
    built = sample(quantity_text=source, unit="千克")
    fact = verify(built, candidate(built, "quantity", text_index=1, unit="千克"))
    assert fact["unit"] == "千克" and fact["quote"] == source
    assert not fact["applicable"] and status(built, fact) == "待人工确认"
    with pytest.raises(ValueError):
        verify(built, candidate(built, "quantity", text_index=1, unit="箱"))


@pytest.mark.parametrize("kwargs,source,value,unit", [
    ({}, "苹果 29 箱。", "29", "箱"), ({}, "苹果 30 千克。", "30", "千克"),
    ({"table_supplier": "B"}, "苹果 30 箱。", "30", "箱"),
    ({"sku_text": "F-APPLE（库存）"}, "苹果 30 箱。", "30", "箱"),
])
def test_unlabelled_count_cannot_borrow_a_different_value_unit_supplier_or_sku(kwargs, source, value, unit):
    built = sample(quantity_text=source, **kwargs)
    with pytest.raises(ValueError):
        verify(built, candidate(built, "quantity", text_index=1, value=value, unit=unit))


def test_conflicting_tax_metadata_still_needs_the_existing_correction():
    built = sample()
    body = candidate(built, "price", text_index=4, value="48", unit="元/箱") | {"tax_basis": "excluded"}
    with pytest.raises(ValueError, match="fact_tax_basis"):
        verify(built, body)
    fact = verify(built, body | {"tax_basis": None})
    assert status(built, fact) == "资料冲突"


def test_v21_facts_and_manifest_still_keep_the_frozen_identity():
    built = sample()
    fact = verify(built, candidate(built, "quantity", ["C2", "D2"]), "dynamic-rules-v21")
    plan, complete = review_plan(built[1], built[0], rule_version="dynamic-rules-v21", item_bindings=built[2])
    identity = digest({"fact": fact, "complete": complete, "manifest": [m for _, _, m in plan["A"]]})
    path = Path(__file__).resolve().parents[2] / "evals/cases/p8-v21-source-identities.json"
    assert identity == json.loads(path.read_text(encoding="utf-8"))["identity"]
    with pytest.raises(ValueError):
        verify(built, candidate(built, "price", ["E2", "F2"], value="48", unit=""), "dynamic-rules-v21")


@pytest.mark.parametrize("version,calls,expected", [("dynamic-rules-v21", 2, "partial"),
    ("dynamic-rules-v22", 1, "completed")])
def test_source_proof_repairs_known_metadata_without_another_model_call(monkeypatch, version, calls, expected):
    monkeypatch.setattr("backend.app.agent.dynamic.BINDING_RULE_VERSION", version)
    built = sample(quantity_text="苹果 30 千克，按总重量交付；未列箱数。", unit="千克")
    bad = [candidate(built, "quantity", text_index=1, unit="kg"),
           candidate(built, "price", ["C2", "D2", "E2", "F2"], value="48", unit="元/箱")
           | {"currency": "CNY", "per_unit": "箱", "tax_basis": "excluded"}]

    class Provider:
        context_window = 32768
        calls = 0

        def decide(self, messages, tools, **options):
            return call("review_checklist", {})

        def extract(self, messages, schema, **options):
            self.calls += 1
            return call(schema["function"]["name"], {"facts": bad})

    provider = Provider()
    cache = {}
    result = DynamicAgent(built[1], provider, built[0], item_bindings=built[2],
        cache_save=lambda key, fingerprint, raw: cache.update({(key, fingerprint): raw})).ask("正式核验", operation="review")
    assert provider.calls == calls and result["status"] == expected
    if version == "dynamic-rules-v22":
        progress = result["payload"]["batch_coverage"][0]
        assert progress["source_repaired_count"] == 2
        assert progress["initial_rejection_codes"] == {"fact_value": 1, "fact_unit": 1}
        assert progress["rejection_codes"] == {}
        actual = {f["criterion_id"]: f for f in result["payload"]["facts"]}
        assert actual["quantity"]["unit"] == "千克" and not actual["quantity"]["applicable"]
        assert actual["price"]["unit"] == "" and actual["price"]["currency"] is None
        for body in bad:
            fact = actual[body["criterion_id"]]
            assert fact["evidence_refs"] == body["evidence_refs"] and fact["quote"] == body["quote"]
            assert status(built, fact) == "待人工确认"
        assert any(e["summary"].get("source_repaired_count") == 2 for e in safe_trace_events(result["events"]))

        class CacheOnly(Provider):
            def extract(self, messages, schema, **options):
                raise AssertionError("verified cache must read without another extraction")

        reused = DynamicAgent(built[1], CacheOnly(), built[0], item_bindings=built[2],
            cache_load=lambda key, fingerprint: cache.get((key, fingerprint))).ask("正式核验", operation="review")
        assert reused["status"] == "completed" and reused["payload"]["facts"] == result["payload"]["facts"]

        class Fresh(Provider):
            def extract(self, messages, schema, **options):
                self.calls += 1
                return call(schema["function"]["name"], next(iter(cache.values())))

        fresh = Fresh()
        invalid = DynamicAgent(built[1], fresh, built[0], item_bindings=built[2],
            cache_load=lambda key, fingerprint: {"facts": bad}).ask("正式核验", operation="review")
        assert fresh.calls == 1 and invalid["status"] == "completed"
        assert any(e.get("tool") == "batch_cache" and e.get("error") == "cache_invalid" for e in invalid["events"])


def test_source_repair_does_not_replace_an_explicit_quantity_with_an_inventory_value():
    built = sample(quantity_text="数量 20 箱；库存 30 箱。")
    body = candidate(built, "quantity", text_index=1, value="20", unit="kg")
    assert _source_repair_fact(body, built[0], built[1], "A", review_bindings(built[2], built[0], built[1]),
                               "dynamic-rules-v22") is None


def test_budget_stop_keeps_a_source_repaired_conflict_and_its_count():
    built = sample()
    bad = [candidate(built, "price", text_index=4, value="48", unit="元/箱") | {"tax_basis": "excluded"},
           candidate(built, "sku", text_index=5, value="F-APPLE", unit="")]

    class Provider:
        context_window = 32768

        def decide(self, messages, tools, **options):
            return call("review_checklist", {})

        def extract(self, messages, schema, **options):
            return call(schema["function"]["name"], {"facts": bad})

    result = DynamicAgent(built[1], Provider(), built[0], item_bindings=built[2],
        budget=Budget(max_calls=2)).ask("正式核验", operation="review")
    assert result["status"] == "partial" and result["error"] == "model_budget"
    assert len(result["payload"]["facts"]) == 1
    assert result["payload"]["facts"][0]["tax_conflict"]
    assert not any(c["is_formal"] for c in result["payload"]["checks"])
    assert any(e["summary"].get("source_repaired_count") == 1 for e in safe_trace_events(result["events"]))


def test_v22_validated_fact_and_plan_identity_is_unchanged_by_the_repair_strategy():
    built = sample(quantity_text="苹果 30 箱，每箱 6 千克。")
    facts = [verify(built, candidate(built, "quantity", text_index=1), "dynamic-rules-v22"),
             verify(built, candidate(built, "price", ["E2", "F2"], value="48", unit=""), "dynamic-rules-v22")]
    plan, complete = review_plan(built[1], built[0], rule_version="dynamic-rules-v22", item_bindings=built[2])
    identity = digest({"facts": facts, "complete": complete, "manifest": [m for _, _, m in plan["A"]]})
    path = Path(__file__).resolve().parents[2] / "evals/cases/p8-v22-manual-identities.json"
    assert identity == json.loads(path.read_text(encoding="utf-8"))["identity"]
