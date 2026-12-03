"""Regressions from the frozen November 16 first observations, not new holdouts."""

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from backend.app.criteria.facts import (
    BINDING_RULE_VERSION,
    evaluate_checklist,
    fact_source_refs,
    revalidate_fact,
    validate_fact,
)
from backend.app.criteria.item_bindings import validate_bindings
from backend.app.criteria.models import ChecklistDefinition
from backend.app.evidence.models import Document
from backend.app.evidence.repository import EvidenceRepository, digest
from backend.app.parsing import EvidenceBlock, ParseResult

INPUT = Path(__file__).resolve().parents[2] / "evals/acceptance/fresh-material-20261116"


def sample(name, replacements=None):
    case = deepcopy(next(c for c in json.loads((INPUT / "sources.json").read_bytes())["cases"]
                         if c["case_id"] == name))
    definition = ChecklistDefinition.model_validate({"items": [case["item"]], "criteria": case["criteria"]})
    documents = []
    for source in case["sources"]:
        source_id = source["source_id"]
        blocks = []
        for row, values in enumerate(source["rows"], 1):
            for column, text in zip("AB", values, strict=True):
                cell = f"{column}{row}"
                text = (replacements or {}).get((source_id, cell), text)
                blocks.append(EvidenceBlock(cell, source_id, text, sheet="资料", cell=cell))
        parsed = ParseResult(source_id, "fresh-fixture", "complete", tuple(blocks),
                             total_sheets=1, processed_sheets=("资料",))
        documents.append(Document(source_id, sha256((INPUT / source["path"]).read_bytes()).hexdigest(),
                                  source["role"], source["supplier_handle"], case["item"]["specification"], parsed))
    repo = EvidenceRepository("case", 1, documents)
    entries = []
    for source in case["sources"]:
        doc = next(d for d in repo.documents if d.document_id == source["source_id"])
        cells = {b.cell: b for b in repo.blocks if b.document_id == doc.document_id}
        entry = {"document_id": doc.document_id, "source_sha256": doc.source_hash,
                 "parser_version": "fresh-fixture", "item_id": "product", "selector": {"kind": "whole"},
                 "single_item_confirmed": True, "identifier_class": "sku",
                 "supplier_sku": case["item"]["specification"],
                 "anchor": {"evidence_refs": [cells["B1"].evidence_id], "quote": cells["B1"].text},
                 "sku_anchor": {"evidence_refs": [cells["B3"].evidence_id], "quote": cells["B3"].text}}
        if source["source_name_confirmation"]:
            entry["source_name"] = source["source_name_confirmation"]
        entries.append(entry)
    payload = {"schema_version": 1, "case_id": repo.case_id, "snapshot_id": repo.snapshot_id,
               "checklist_version_id": "confirmed", "checklist_digest": digest(definition.model_dump(mode="json")),
               "entries": validate_bindings(entries, definition, repo).payload()}
    return definition, repo, {"version_id": "bindings", "digest": digest(payload), "payload": payload}


def candidate(built, source, criterion, cells, value, unit, **basis):
    selected = [next(b for b in built[1].blocks if b.document_id == source and b.cell == cell) for cell in cells]
    return {"criterion_id": criterion, "item_id": "product", "supplier": selected[0].supplier,
            "value": value, "unit": unit, "evidence_refs": [b.evidence_id for b in selected],
            "quote": " ".join(b.text for b in selected), **basis}


def verify(built, body, version=BINDING_RULE_VERSION):
    return validate_fact(body, built[0], built[1], body["supplier"], rule_version=version, item_bindings=built[2])


def status(built, fact):
    supplier = fact["supplier"]
    checks = evaluate_checklist(built[0], [fact], {supplier: True}, snapshot_id=built[1].snapshot_id,
                                rule_version=BINDING_RULE_VERSION, item_coverage={supplier: {"product": True}},
                                item_bindings=built[2])
    return next(c["business_status"] for c in checks if c["criterion_id"] == fact["criterion_id"])


@pytest.mark.parametrize("case,source,value,unit,start,calendar,expected", [
    ("charger", "charger_a_quote", "4", "个自然日", "订单确认", "natural_days", "满足"),
    ("charger", "charger_b_quote", "6", "个自然日", "订单确认", "natural_days", "不满足"),
    ("printer", "printer_a_quote", "3", "个工作日", "签收订单", "working_days", "满足"),
    ("printer", "printer_b_quote", "4", "个自然日", "订单确认", "natural_days", "待人工确认"),
    ("ssd", "ssd_a_quote", "2", "个自然日", "订单确认", "natural_days", "满足"),
    ("ssd", "ssd_b_quote", "3", "个工作日", "订单确认", "working_days", "待人工确认"),
])
def test_terminal_delivery_is_not_an_extra_start_event(case, source, value, unit, start, calendar, expected):
    built = sample(case)
    body = candidate(built, source, "delivery", ["A6", "B6"], value, unit, start_event=start, calendar=calendar)
    fact = verify(built, body)
    assert fact["start_event"] == start and fact["calendar"] == calendar and not fact["ambiguous"]
    assert fact["quote"] == body["quote"] and status(built, fact) == expected


def test_a_literal_delivery_start_is_preserved_instead_of_being_deleted():
    built = sample("charger", {("charger_a_quote", "B6"): "交付后4个自然日交付。"})
    body = candidate(built, "charger_a_quote", "delivery", ["A6", "B6"], "4", "个自然日", start_event="交付")
    fact = verify(built, body)
    assert fact["start_event"] == "交付" and status(built, fact) == "待人工确认"


def test_alternative_start_events_are_not_resolved_from_the_buyers_rule():
    built = sample("charger", {("charger_a_quote", "B6"): "订单确认后或收到付款后4个自然日交付。"})
    body = candidate(built, "charger_a_quote", "delivery", ["A6", "B6"], "4", "个自然日")
    fact = verify(built, body)
    assert fact["start_event"] is None and fact["ambiguous"] and status(built, fact) == "待人工确认"


@pytest.mark.parametrize("cells", [["B5"], ["A5", "B5"]])
def test_same_row_tax_conflict_does_not_depend_on_primary_label_selection(cells):
    built = sample("ssd")
    body = candidate(built, "ssd_a_quote", "price", cells, "510", "元/件")
    fact = verify(built, body)
    assert fact["tax_conflict"] and status(built, fact) == "资料冲突"
    assert fact["value"] == "510" and fact["quote"] == body["quote"]
    ids = {b.evidence_id for b in built[1].blocks if b.document_id == "ssd_a_quote" and b.cell in {"A5", "B5"}}
    assert ids <= set(fact_source_refs(fact))


@pytest.mark.parametrize("qualification", ["如果随附发票说明写单价含税则调整", "历史发票说明写单价含税"])
def test_same_row_history_or_condition_is_not_a_current_tax_conflict(qualification):
    built = sample("ssd", {("ssd_a_quote", "B5"): "510元/件，不含税；" + qualification + "。"})
    fact = verify(built, candidate(built, "ssd_a_quote", "price", ["B5"], "510", "元/件"))
    assert not fact["tax_conflict"] and status(built, fact) == "待人工确认"


def test_old_v23_derived_facts_keep_their_original_interpretation_and_identity():
    built = sample("charger")
    body = candidate(built, "charger_a_quote", "delivery", ["A6", "B6"], "4", "个自然日")
    old = verify(built, body, "dynamic-rules-v23")
    assert old["start_event"] is None and old["ambiguous"]
    assert revalidate_fact(old, built[0], built[1], "a", rule_version="dynamic-rules-v23", item_bindings=built[2]) == old
    built = sample("ssd")
    old = verify(built, candidate(built, "ssd_a_quote", "price", ["B5"], "510", "元/件"), "dynamic-rules-v23")
    assert not old["tax_conflict"]
    assert revalidate_fact(old, built[0], built[1], "a", rule_version="dynamic-rules-v23", item_bindings=built[2]) == old
