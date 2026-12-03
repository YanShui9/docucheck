"""Observed no-quote/label failures and independent price context regressions."""

import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from backend.app.agent.diagnostics import safe_trace_events
from backend.app.agent.dynamic import DynamicAgent, review_plan
from backend.app.criteria.facts import (
    BINDING_RULE_VERSION,
    fact_source_refs,
    revalidate_fact,
)
from backend.app.criteria.item_bindings import ItemBindingEntry, validate_bindings
from backend.app.evidence.repository import EvidenceRepository, digest
from backend.app.parsing import EvidenceBlock
from backend.tests.test_dynamic_agent import call
from backend.tests.test_fresh_material_validation import (
    candidate,
    sample,
    status,
    verify,
)
from backend.tests.test_item_binding_review import Provider


def with_supplier_names(built, names=None, *, only_b=False):
    definition, original, frozen = built
    documents = [d for d in original.documents if not only_b or d.supplier == "b"]
    blocks = tuple(b for b in original.blocks if not only_b or b.supplier == "b")
    names = names or {"a": "景川电子甲", "b": "景川电子乙"}
    names = {k: v for k, v in names.items() if not only_b or k == "b"}
    repo = EvidenceRepository(original.case_id, original.revision, documents, snapshot_id=original.snapshot_id,
                              scoped_blocks=blocks, supplier_names=names)
    if only_b:
        requests = [{k: v for k, v in entry.items() if k in ItemBindingEntry.model_fields}
                    for entry in frozen["payload"]["entries"]
                    if entry["document_id"] in {d.document_id for d in documents}]
        payload = deepcopy(frozen["payload"])
        payload["entries"] = validate_bindings(requests, definition, repo).payload()
        frozen = {**frozen, "digest": digest(payload), "payload": payload}
    return definition, repo, frozen


def with_row_note(built, source, cell, text):
    definition, original, frozen = built
    documents = [replace(d, parsed=replace(d.parsed, blocks=(*d.parsed.blocks,
                  EvidenceBlock(cell, source, text, sheet="资料", cell=cell)))) if d.document_id == source else d
                 for d in original.documents]
    repo = EvidenceRepository(original.case_id, original.revision, documents)
    requests = []
    for old in frozen["payload"]["entries"]:
        entry = {k: v for k, v in old.items() if k in ItemBindingEntry.model_fields}
        cells = {b.cell: b for b in repo.blocks if b.document_id == entry["document_id"]}
        entry["anchor"] = {"evidence_refs": [cells["B1"].evidence_id], "quote": cells["B1"].text}
        entry["sku_anchor"] = {"evidence_refs": [cells["B3"].evidence_id], "quote": cells["B3"].text}
        requests.append(entry)
    payload = {**frozen["payload"], "snapshot_id": repo.snapshot_id,
               "entries": validate_bindings(requests, definition, repo).payload()}
    return definition, repo, {**frozen, "digest": digest(payload), "payload": payload}


@pytest.mark.parametrize("case,source,value,unit,names,expected", [
    ("charger", "charger_a_quote", "88", "元/个", {"a": "景川电子甲", "b": "景川电子乙"}, "满足"),
    ("charger", "charger_b_quote", "95", "元/个", {"a": "景川电子甲", "b": "景川电子乙"}, "不满足"),
    ("printer", "printer_a_quote", "400", "元/台", {"a": "信禾设备甲", "b": "信禾设备乙"}, "满足"),
    ("ssd", "ssd_b_quote", "500", "元/件", {"a": "云桥存储甲", "b": "云桥存储乙"}, "满足"),
])
def test_verified_supplier_and_other_metric_units_do_not_change_explicit_unit_price(case, source, value, unit, names, expected):
    built = with_supplier_names(sample(case), names)
    fact = verify(built, candidate(built, source, "price", ["A5", "B5"], value, unit))
    assert fact["price_scope_state"] == "resolved" and status(built, fact) == expected


def test_supplier_mismatch_stays_unresolved_and_name_changes_only_new_plan_identity():
    matching = with_supplier_names(sample("charger"))
    mismatch = with_supplier_names(sample("charger"), {"a": "不同供应商", "b": "景川电子乙"})
    fact = verify(mismatch, candidate(mismatch, "charger_a_quote", "price", ["A5", "B5"], "88", "元/个"))
    assert fact["price_scope_state"] == "unclear" and status(mismatch, fact) == "待人工确认"
    def plan(built, version):
        return review_plan(built[1], built[0], rule_version=version, item_bindings=built[2])[0]
    assert plan(matching, "dynamic-rules-v24") == plan(mismatch, "dynamic-rules-v24")
    assert plan(matching, BINDING_RULE_VERSION)["a"][0][2]["input_digest"] != plan(mismatch, BINDING_RULE_VERSION)["a"][0][2]["input_digest"]


@pytest.mark.parametrize("criterion,cell,value,unit", [
    ("quantity", "B4", "24", "个"), ("price", "B5", "88", "元/个"),
    ("delivery", "B6", "4", "个自然日"),
])
def test_single_value_cell_uses_only_its_confirmed_immediate_label(criterion, cell, value, unit):
    built = sample("charger")
    body = candidate(built, "charger_a_quote", criterion, [cell], value, unit)
    fact = verify(built, body)
    row = cell[1:]
    refs = {b.evidence_id for b in built[1].blocks if b.document_id == "charger_a_quote" and b.cell in {"A" + row, cell}}
    assert refs <= set(fact_source_refs(fact)) and fact["quote"] == body["quote"]
    assert not fact["ambiguous"] and fact["value"] == value


def test_single_value_cell_does_not_silently_change_old_v24_validation():
    built = sample("charger")
    body = candidate(built, "charger_a_quote", "quantity", ["B4"], "24", "个")
    with pytest.raises(ValueError, match="fact_criterion"):
        verify(built, body, "dynamic-rules-v24")
    old = verify(built, candidate(built, "charger_a_quote", "quantity", ["A4", "B4"], "24", "个"), "dynamic-rules-v24")
    assert revalidate_fact(old, built[0], built[1], "a", rule_version="dynamic-rules-v24", item_bindings=built[2]) == old


class CapturedPrinter(Provider):
    """Observed B candidates; only opaque references are remapped to this fixture."""

    def __init__(self, built, phase):
        super().__init__()
        self.built, self.phase = built, phase

    def extract(self, messages, schema, **options):
        self.batches.append(json.loads(messages[-1].content))
        fixture = Path(__file__).resolve().parents[2] / "evals/cases/fresh-scope-captured-candidates-v1.json"
        facts = deepcopy(json.loads(fixture.read_bytes())["observations"][self.phase]["facts"])
        cells = {b.cell: b for b in self.built[1].blocks if b.document_id == "printer_b_quote"}
        for fact in facts:
            fact["evidence_refs"] = [cells[c].evidence_id for c in fact.pop("cells")]
        return call("DynamicFactCandidates", {"facts": facts})


@pytest.mark.parametrize("phase", ["initial", "feedback"])
def test_observed_unquoted_price_is_not_a_number_or_a_batch_blocker(phase):
    built = with_supplier_names(sample("printer"), {"b": "信禾设备乙"}, only_b=True)
    provider = CapturedPrinter(built, phase)
    result = DynamicAgent(built[1], provider, built[0], item_bindings=built[2]).ask("审查", operation="review")
    assert result["status"] == "completed" and len(provider.batches) == 1
    checks = {c["criterion_id"]: c for c in result["payload"]["checks"]}
    assert {k: c["business_status"] for k, c in checks.items()} == {
        "quantity": "满足", "price": "证据不足", "delivery": "待人工确认"}
    assert all(c["is_formal"] for c in checks.values())
    assert not [f for f in result["payload"]["facts"] if f["criterion_id"] == "price"]
    assert result["payload"]["batch_coverage"][0]["explicit_unquoted_count"] == 1
    tools = [e["summary"] for e in safe_trace_events(result["events"]) if e["kind"] == "agent_tool"]
    assert sum(e.get("explicit_unquoted_count", 0) for e in tools) == 1


@pytest.mark.parametrize(("version", "expected"), [
    (BINDING_RULE_VERSION, "completed"),
    ("dynamic-rules-v29", "partial"),
])
def test_explicit_decline_wording_uses_current_extraction_version(version, expected):
    text = "本次不报价。"
    built = with_supplier_names(sample("printer", {("printer_b_quote", "B5"): text}),
                                {"b": "信禾设备乙"}, only_b=True)

    class DeclinedPrice(CapturedPrinter):
        def extract(self, messages, schema, **options):
            reply = super().extract(messages, schema, **options)
            price = reply.tool_calls[0]["args"]["facts"][1]
            price.update(value=text, quote="不含税单价 " + text)
            return reply

    agent = DynamicAgent(built[1], DeclinedPrice(built, "initial"), built[0], item_bindings=built[2])
    agent.rule_version = version
    result = agent.ask("审查", operation="review")
    assert result["status"] == expected
    if expected == "completed":
        price = next(c for c in result["payload"]["checks"] if c["criterion_id"] == "price")
        assert price["is_formal"] and price["business_status"] == "证据不足"
        assert result["payload"]["batch_coverage"][0]["explicit_unquoted_count"] == 1
        assert all(f["criterion_id"] != "price" for f in result["payload"]["facts"])


@pytest.mark.parametrize("text", ["伍佰元/台，不含税。", "本次未报价，但可按400元/台供货。",
                                  "本次不报价，但可按400元/台供货。"])
def test_unquoted_normalization_cannot_erase_an_actual_or_qualified_price(text):
    built = with_supplier_names(sample("printer", {("printer_b_quote", "B5"): text}), {"b": "信禾设备乙"}, only_b=True)
    # Keep the model's placeholder value, but use the full actual source quote.
    class FullSource(CapturedPrinter):
        def extract(self, messages, schema, **options):
            reply = super().extract(messages, schema, **options)
            price = reply.tool_calls[0]["args"]["facts"][1]
            price["quote"] = "不含税单价 " + text
            return reply
    result = DynamicAgent(built[1], FullSource(built, "initial"), built[0], item_bindings=built[2]).ask("审查", operation="review")
    assert result["status"] == "partial" and not any(c["is_formal"] for c in result["payload"]["checks"])


def test_unquoted_statement_from_another_batch_still_fails_candidate_scope(monkeypatch):
    from backend.app.agent import dynamic
    built = with_supplier_names(sample("printer"), {"b": "信禾设备乙"}, only_b=True)
    original = dynamic._batches
    def split(blocks):
        batches, issues = original(blocks)
        return [batches[0][:6], batches[0][6:]], issues
    monkeypatch.setattr(dynamic, "_batches", split)
    class OutsideBatch(CapturedPrinter):
        def extract(self, messages, schema, **options):
            reply = super().extract(messages, schema, **options)
            if len(self.batches) == 1:
                reply.tool_calls[0]["args"]["facts"] = [reply.tool_calls[0]["args"]["facts"][1]]
            return reply
    result = DynamicAgent(built[1], OutsideBatch(built, "initial"), built[0], item_bindings=built[2]).ask("审查", operation="review")
    assert result["status"] == "partial"
    assert result["payload"]["batch_coverage"][0]["rejection_codes"] == {"candidate_scope": 1}


@pytest.mark.parametrize("criterion,value_cell,note_cell,value,unit,note", [
    ("quantity", "B4", "C4", "24", "个", "库存数量，未承诺本次供货"),
    ("delivery", "B6", "C6", "4", "个自然日", "仅供参考，未承诺本次交期"),
])
def test_single_value_context_cannot_ignore_other_confirmed_cells_in_its_row(criterion, value_cell, note_cell, value, unit, note):
    built = with_row_note(sample("charger"), "charger_a_quote", note_cell, note)
    with pytest.raises(ValueError, match="fact_criterion"):
        verify(built, candidate(built, "charger_a_quote", criterion, [value_cell], value, unit))


def test_unquoted_field_with_conditional_numeric_price_in_same_row_is_not_filtered():
    built = with_row_note(sample("printer"), "printer_b_quote", "C5", "如采购24台则400元/台")
    built = with_supplier_names(built, {"b": "信禾设备乙"}, only_b=True)
    result = DynamicAgent(built[1], CapturedPrinter(built, "initial"), built[0], item_bindings=built[2]).ask("审查", operation="review")
    assert result["status"] == "partial" and not any(c["is_formal"] for c in result["payload"]["checks"])


def test_confirmed_negative_name_is_not_erased_by_a_single_value_reference():
    built = sample("ssd", {("ssd_a_quote", "A4"): "非移动SSD采购数量"})
    requests = [{k: v for k, v in entry.items() if k in ItemBindingEntry.model_fields}
                for entry in built[2]["payload"]["entries"]]
    next(e for e in requests if e["document_id"] == "ssd_a_quote")["source_name"] = "非移动SSD"
    payload = {**built[2]["payload"], "entries": validate_bindings(requests, built[0], built[1]).payload()}
    built = built[0], built[1], {**built[2], "payload": payload, "digest": digest(payload)}
    with pytest.raises(ValueError, match="fact_criterion"):
        verify(built, candidate(built, "ssd_a_quote", "quantity", ["B4"], "12", "件"))


def test_unquoted_statement_for_another_criterion_group_is_not_filtered(monkeypatch):
    from backend.app.agent import dynamic
    built = with_supplier_names(sample("printer"), {"b": "信禾设备乙"}, only_b=True)
    original = dynamic._criterion_groups
    def split(definition):
        group = original(definition)[0]
        return [group[:1], group[1:]]
    monkeypatch.setattr(dynamic, "_criterion_groups", split)
    class WrongCriterion(CapturedPrinter):
        def extract(self, messages, schema, **options):
            reply = super().extract(messages, schema, **options)
            facts = reply.tool_calls[0]["args"]["facts"]
            allowed = {c["criterion_id"] for c in self.batches[-1]["criteria"]}
            reply.tool_calls[0]["args"]["facts"] = ([facts[1]] if len(self.batches) == 1 else
                                                    [f for f in facts if f["criterion_id"] in allowed])
            return reply
    result = DynamicAgent(built[1], WrongCriterion(built, "initial"), built[0], item_bindings=built[2]).ask("审查", operation="review")
    assert result["status"] == "partial"
    assert result["payload"]["batch_coverage"][0]["rejection_codes"] == {"candidate_criterion": 1}
