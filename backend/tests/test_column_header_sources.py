"""Column titles must be proved from original coordinates, not numeric guesses."""

import json
from pathlib import Path

import pytest

from backend.app.agent.dynamic import DynamicAgent
from backend.app.criteria.facts import (
    BINDING_RULE_VERSION,
    fact_source_refs,
    revalidate_fact,
)
from backend.app.criteria.item_bindings import validate_bindings
from backend.app.criteria.models import ChecklistDefinition
from backend.app.criteria.validation import source_span
from backend.app.evidence.models import Document
from backend.app.evidence.repository import EvidenceRepository, digest
from backend.app.parsing import EvidenceBlock, ParseResult
from backend.tests.test_dynamic_agent import call
from backend.tests.test_fresh_material_validation import candidate, status, verify
from backend.tests.test_item_binding_review import Provider


def sample(edits=None):
    root = Path(__file__).resolve().parents[2] / "evals/acceptance/fresh-layout-20261117"
    case = json.loads((root / "sources.json").read_bytes())["cases"][0]
    definition = ChecklistDefinition.model_validate({"items": [case["item"]], "criteria": case["criteria"]})
    documents = []
    for source in case["sources"]:
        cells = {**source["cells"], **(edits or {})} if source["supplier_handle"] == "a" else source["cells"]
        blocks = tuple(EvidenceBlock(cell, source["source_id"], text, sheet=source["sheet"], cell=cell)
                       for cell, text in cells.items() if text is not None)
        documents.append(Document(source["source_id"], digest(cells), source["role"], source["supplier_handle"],
            case["item"]["specification"], ParseResult(source["source_id"], "column-fixture", "complete", blocks,
                total_sheets=1, processed_sheets=(source["sheet"],))))
    repo = EvidenceRepository("case", 1, documents, supplier_names={s["supplier_handle"]: s["supplier_name"] for s in case["sources"]})
    entries = []
    for document in repo.documents:
        cells = {b.cell: b for b in repo.blocks if b.document_id == document.document_id}
        entries.append({"document_id": document.document_id, "source_sha256": document.source_hash,
            "parser_version": "column-fixture", "item_id": "product", "selector": {"kind": "whole"},
            "single_item_confirmed": True, "identifier_class": "sku", "supplier_sku": "FAN-V3",
            "anchor": {"evidence_refs": [cells["B1"].evidence_id], "quote": cells["B1"].text},
            "sku_anchor": {"evidence_refs": [cells["B3"].evidence_id], "quote": cells["B3"].text}})
    payload = {"schema_version": 1, "case_id": repo.case_id, "snapshot_id": repo.snapshot_id,
        "checklist_version_id": "confirmed", "checklist_digest": digest(definition.model_dump(mode="json")),
        "entries": validate_bindings(entries, definition, repo).payload()}
    return definition, repo, {"version_id": "bindings", "digest": digest(payload), "payload": payload}


@pytest.mark.parametrize("criterion,column,value,unit", [
    ("quantity", "A", "10", "台"), ("price", "B", "68", "元/台"), ("delivery", "C", "3", "个自然日"),
])
@pytest.mark.parametrize("pair", [False, True])
def test_column_fact_preserves_primary_quote_context_and_revalidation(criterion, column, value, unit, pair):
    built = sample()
    cells = [column + "5", column + "6"] if pair else [column + "6"]
    body = candidate(built, "fan_a_quote", criterion, cells, value, unit)
    fact = verify(built, body)
    assert not fact["ambiguous"] and status(built, fact) == "满足"
    assert fact["quote"] == body["quote"] and fact["value"] == value
    expected = {b.evidence_id for b in built[1].blocks if b.document_id == "fan_a_quote" and b.cell in {column + "5", column + "6"}}
    assert expected <= set(fact_source_refs(fact))
    contexts = fact["context_sources"]
    assert [set(c["evidence_refs"]) for c in contexts] == [
        {b.evidence_id for b in built[1].blocks if b.document_id == "fan_a_quote" and b.cell in cells}
        for cells in ({"A5", "B5", "C5"}, {"A6", "B6", "C6"})]
    for context in contexts:
        source_span(built[1], context["evidence_refs"], context["quote"])
    assert revalidate_fact(fact, built[0], built[1], "a", rule_version=BINDING_RULE_VERSION, item_bindings=built[2]) == fact


@pytest.mark.parametrize("edits", [
    {"A5": "库存样品数量"}, {"B5": "采购数量"},
    {"D5": "备注", "D6": "只有样品"}, {"C6": None},
    {"A7": "100台", "B7": "30元/台，含税。", "C7": "订单确认后1自然日"},
])
def test_incomplete_or_ambiguous_table_does_not_establish_a_column(edits):
    built = sample(edits)
    with pytest.raises(ValueError):
        verify(built, candidate(built, "fan_a_quote", "quantity", ["A5", "A6"], "10", "台"))


def test_title_from_another_column_cannot_label_a_value():
    built = sample()
    with pytest.raises(ValueError):
        verify(built, candidate(built, "fan_a_quote", "quantity", ["A5", "B6"], "68", "台"))


def test_price_qualifications_and_external_notes_stay_visible():
    built = sample({"A8": "价格说明", "B8": "最终另行议价。"})
    fact = verify(built, candidate(built, "fan_a_quote", "price", ["B6"], "68", "元/台"))
    assert status(built, fact) == "待人工确认"
    refs = {b.evidence_id for b in built[1].blocks if b.document_id == "fan_a_quote" and b.cell in {"A8", "B8"}}
    assert refs <= set(fact_source_refs(fact))


def test_value_only_tax_conflict_uses_the_proved_title_and_complete_original():
    built = sample({"B6": "68元/台，不含税；随附发票说明写单价含税。"})
    fact = verify(built, candidate(built, "fan_a_quote", "price", ["B6"], "68", "元/台"))
    assert fact["tax_conflict"] and status(built, fact) == "资料冲突"


def test_price_qualification_in_a_sibling_column_is_not_discarded():
    built = sample({"A6": "10台，本次价格另行议定。"})
    fact = verify(built, candidate(built, "fan_a_quote", "price", ["B6"], "68", "元/台"))
    assert status(built, fact) == "待人工确认"
    sibling = next(b for b in built[1].blocks if b.document_id == "fan_a_quote" and b.cell == "A6")
    assert sibling.evidence_id in fact_source_refs(fact)


def test_pair_cannot_omit_the_original_price_qualification():
    built = sample()
    body = candidate(built, "fan_a_quote", "price", ["B5", "B6"], "68", "元/台")
    body["quote"] = "含税单价 68元/台"
    with pytest.raises(ValueError):
        verify(built, body)


def test_complete_second_data_row_after_a_gap_cannot_be_ignored():
    built = sample({"A8": "100台", "B8": "30元/台，含税。", "C8": "订单确认后1自然日交付。"})
    with pytest.raises(ValueError):
        verify(built, candidate(built, "fan_a_quote", "quantity", ["A6"], "10", "台"))


def test_disclaimer_explicitly_covering_the_row_affects_other_columns():
    built = sample({"C6": "订单确认后3个自然日交付。以上数据仅为样品参考，不承诺供货。"})
    fact = verify(built, candidate(built, "fan_a_quote", "quantity", ["A6"], "10", "台"))
    assert fact["ambiguous"] and status(built, fact) == "待人工确认"
    statement = next(b for b in built[1].blocks if b.document_id == "fan_a_quote" and b.cell == "C6")
    assert statement.evidence_id in fact_source_refs(fact)


@pytest.mark.parametrize("cells", [["A6"], ["A5", "A6"]])
def test_v25_keeps_its_original_rejection(cells):
    built = sample()
    with pytest.raises(ValueError):
        verify(built, candidate(built, "fan_a_quote", "quantity", cells, "10", "台"), "dynamic-rules-v25")


@pytest.mark.parametrize("pair", [False, True])
def test_complete_agent_review_of_both_suppliers_needs_no_semantic_retry(pair):
    built = sample()
    class ColumnProvider(Provider):
        def extract(self, messages, schema, **options):
            data = json.loads(messages[-1].content)
            self.batches.append(data)
            supplier = data["supplier"]
            values = ("10", "68", "3") if supplier == "a" else ("8", "74", "6")
            facts = [candidate(built, f"fan_{supplier}_quote", key,
                [column + "5", column + "6"] if pair else [column + "6"], value, unit)
                for key, column, value, unit in zip(("quantity", "price", "delivery"), "ABC", values,
                    ("台", "元/台", "个自然日"), strict=True)]
            return call("DynamicFactCandidates", {"facts": facts})
    provider = ColumnProvider()
    result = DynamicAgent(built[1], provider, built[0], item_bindings=built[2]).ask("审查", operation="review")
    assert result["status"] == "completed" and len(provider.batches) == 2
    assert all(c["is_formal"] and c["business_status"] == ("满足" if c["supplier"] == "a" else "不满足")
               for c in result["payload"]["checks"])
