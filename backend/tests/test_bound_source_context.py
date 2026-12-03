"""Source labels, values and units remain separate from checklist display names."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from backend.app.agent.dynamic import DynamicAgent, _anchor_repair_fact, review_plan
from backend.app.criteria.facts import (
    BINDING_RULE_VERSION,
    evaluate_checklist,
    fact_source_refs,
    revalidate_fact,
    validate_fact,
)
from backend.app.criteria.item_bindings import review_bindings, validate_bindings
from backend.app.criteria.models import ChecklistDefinition
from backend.app.evidence.models import Document
from backend.app.evidence.repository import EvidenceRepository, digest
from backend.app.parsing import EvidenceBlock, ParseResult
from backend.tests.test_dynamic_agent import call


def sample(*, note="不含税；另有税务补充", unit="箱", extra_row=False, quantity_header="数量", quantity_name="箱数",
           price_text="苹果单价 48 元/箱，不含税；随附发票说明却写单价含税。",
           item_text="红富士苹果", sku_text="F-APPLE", title_text="青禾 / 红富士苹果 F-APPLE",
           quantity_text="交付数量:30 箱，每箱 6 千克。", table_supplier="A", vendor_text="青禾"):
    data = {
        "items": [{"item_id": "apple", "name": "红富士苹果", "specification": "F-APPLE"}],
        "criteria": [
            {"criterion_id": "quantity", "item_id": "apple", "name": quantity_name,
             "rule": {"type": "numeric", "operator": "eq", "value": "30", "unit": "箱"}},
            {"criterion_id": "delivery", "item_id": "apple", "name": "工作日交期",
             "rule": {"type": "duration", "operator": "lte", "value": "3", "calendar": "working_days", "start_event": "签收订单"}},
            {"criterion_id": "sku", "item_id": "apple", "name": "采购型号",
             "rule": {"type": "enum", "operator": "eq", "values": ["F-APPLE"]}},
            {"criterion_id": "price", "item_id": "apple", "name": "不含税单价",
             "rule": {"type": "money", "operator": "lte", "value": "50", "currency": "CNY", "per_unit": "箱", "tax_basis": "excluded"}},
        ],
    }
    # These are explicitly confirmed buyer rules, not claims inferred from quotes.
    definition = ChecklistDefinition.model_validate({**data, "criteria": [
        {**c, "source": {"kind": "user_defined", "reason": "买方明确确认"}}
        for c in data["criteria"]]})
    cells = [(f"{col}1", text) for col, text in zip("ABCDEFG", ["供应商", "品目", quantity_header, "单位", "单价", "备注", "品目名称"], strict=True)]
    cells += [(f"{col}2", text) for col, text in zip("ABCDEFG", [vendor_text, sku_text, "30", unit, "48", note, item_text], strict=True)]
    if extra_row:
        cells += [("C3", "999"), ("D3", unit)]
    table = ParseResult("table", "table-parser", "complete", tuple(
        EvidenceBlock(str(i), "table", text, sheet="报价", cell=cell) for i, (cell, text) in enumerate(cells)),
        total_sheets=1, processed_sheets=("报价",))
    texts = [title_text, quantity_text,
        "苹果交期:签收订单后 2 个工作日送达。", "苹果交期:订单确认后 2 个自然日送达。",
        price_text, "库存 F-APPLE"]
    pdf = ParseResult("pdf", "pdf-parser", "complete", tuple(
        EvidenceBlock(str(i), "pdf", text, page_idx=0) for i, text in enumerate(texts)), total_pages=1, processed_pages=(0,))
    repo = EvidenceRepository("case", 1, [Document("table", "a" * 64, "quote", table_supplier, None, table),
        Document("pdf", "b" * 64, "spec", "A", None, pdf)])
    refs = {b.cell: b for b in repo.blocks if b.document_id == "table"}
    title = next(b for b in repo.blocks if b.document_id == "pdf")
    entries = [
        {"document_id": "table", "source_sha256": "a" * 64, "parser_version": "table-parser", "item_id": "apple",
         "selector": {"kind": "xlsx", "sheet": "报价", "start_row": 2, "end_row": 2, "start_column": 1, "end_column": 7},
         "anchor": {"evidence_refs": [refs["G2"].evidence_id], "quote": refs["G2"].text},
         "identifier_class": "sku", "supplier_sku": "F-APPLE",
         "sku_anchor": {"evidence_refs": [refs["B2"].evidence_id], "quote": refs["B2"].text}},
        {"document_id": "pdf", "source_sha256": "b" * 64, "parser_version": "pdf-parser", "item_id": "apple",
         "selector": {"kind": "pdf", "start_page": 1, "end_page": 1},
         "anchor": {"evidence_refs": [title.evidence_id], "quote": title.text},
         "identifier_class": "sku", "supplier_sku": "F-APPLE",
         "sku_anchor": {"evidence_refs": [title.evidence_id], "quote": title.text}},
    ]
    payload = {"schema_version": 1, "case_id": repo.case_id, "snapshot_id": repo.snapshot_id,
        "checklist_version_id": "confirmed", "checklist_digest": digest(definition.model_dump(mode="json")),
        "entries": validate_bindings(entries, definition, repo).payload()}
    return definition, repo, {"version_id": "bindings", "digest": digest(payload), "payload": payload}


def candidate(built, criterion, cells=None, *, text_index=None, value="30", unit="箱"):
    repo = built[1]
    if cells:
        blocks = [next(b for b in repo.blocks if b.document_id == "table" and b.cell == cell) for cell in cells]
    else:
        blocks = [[b for b in repo.blocks if b.document_id == "pdf"][text_index]]
    return {"criterion_id": criterion, "item_id": "apple", "supplier": "A", "value": value, "unit": unit,
        "evidence_refs": [b.evidence_id for b in blocks], "quote": " ".join(b.text for b in blocks)}


def verify(built, body, version=None):
    return validate_fact(body, built[0], built[1], "A", rule_version=version or BINDING_RULE_VERSION, item_bindings=built[2])


def status(built, fact):
    return next(c for c in evaluate_checklist(built[0], [fact], {"A": True}, snapshot_id=built[1].snapshot_id,
        rule_version=BINDING_RULE_VERSION, item_coverage={"A": {"apple": True}}, item_bindings=built[2])
        if c["criterion_id"] == fact["criterion_id"])["business_status"]


@pytest.mark.parametrize("cells", [["C2", "D2"], ["B2", "C2", "D2", "G2"]])
def test_count_reads_actual_column_labels_and_units_with_confirmed_row(cells):
    built = sample()
    fact = verify(built, candidate(built, "quantity", cells))
    assert not fact["ambiguous"] and fact["quote"] == " ".join(
        next(b.text for b in built[1].blocks if b.document_id == "table" and b.cell == c) for c in cells)
    refs = {b.cell: b.evidence_id for b in built[1].blocks if b.document_id == "table"}
    assert {refs["C1"], refs["D1"], refs["F2"]} <= set(fact_source_refs(fact))
    assert status(built, fact) == "满足"
    assert revalidate_fact(fact, built[0], built[1], "A", rule_version=BINDING_RULE_VERSION, item_bindings=built[2]) == fact


def test_structural_headers_do_not_mask_an_unassigned_business_row():
    built = sample()
    plan, complete = review_plan(built[1], built[0], rule_version=BINDING_RULE_VERSION, item_bindings=built[2])
    assert complete == {"A": {"apple": True}}
    assert any(data.get("table_headers") for _, data, _ in plan["A"])
    other = sample(extra_row=True)
    assert review_plan(other[1], other[0], rule_version=BINDING_RULE_VERSION, item_bindings=other[2])[1] == {"A": {"apple": False}}


@pytest.mark.parametrize("note", ["库存数量，不代表本次交付承诺", "本行数量为样品数量，非本次供货",
    "本次取消交货", "数量30箱为最小起订量"])
def test_unresolved_row_qualification_keeps_count_manual_and_preserves_its_source(note):
    built = sample(note=note)
    fact = verify(built, candidate(built, "quantity", ["C2", "D2"]))
    assert fact["ambiguous"] and status(built, fact) == "待人工确认"


@pytest.mark.parametrize("field,text", [("item_text", "红富士苹果（仅供参考）"),
    ("item_text", "红富士苹果（取消本次供货）"), ("sku_text", "F-APPLE（库存）")])
def test_unselected_identity_qualifications_still_belong_to_the_quantity_context(field, text):
    built = sample(**{field: text})
    fact = verify(built, candidate(built, "quantity", ["C2", "D2"]))
    assert fact["ambiguous"] and status(built, fact) == "待人工确认"
    ref = next(b.evidence_id for b in built[1].blocks if b.text == text)
    assert ref in fact_source_refs(fact)


def test_source_unit_cannot_be_replaced_with_the_buyers_unit():
    built = sample(unit="千克")
    fact = verify(built, candidate(built, "quantity", ["C2", "D2"], unit="千克"))
    assert fact["unit"] == "千克" and status(built, fact) == "待人工确认"
    with pytest.raises(ValueError):
        verify(built, candidate(built, "quantity", ["C2", "D2"], unit="箱"))


def test_cross_row_cells_cannot_become_a_count_fact():
    built = sample(extra_row=True)
    with pytest.raises(ValueError):
        verify(built, candidate(built, "quantity", ["C2", "D3"]))


def test_unknown_first_row_is_not_treated_as_a_structural_quantity_header():
    built = sample(quantity_header="库存数量")
    with pytest.raises(ValueError):
        verify(built, candidate(built, "quantity", ["C2", "D2"]))


def test_header_or_unrelated_price_cell_cannot_be_a_primary_count_reference():
    built = sample()
    for cells in (["C1", "C2", "D2"], ["C2", "D2", "E2"]):
        with pytest.raises(ValueError):
            verify(built, candidate(built, "quantity", cells))


def test_bare_table_price_does_not_gain_a_currency_or_price_unit_from_the_rule():
    built = sample()
    with pytest.raises(ValueError):
        verify(built, candidate(built, "price", ["E2"], value="48", unit="元/箱"))


def test_explicit_supplier_sku_declaration_is_not_a_literal_display_label_match():
    built = sample()
    fact = verify(built, candidate(built, "sku", text_index=0, value="F-APPLE", unit=""))
    assert not fact["ambiguous"] and status(built, fact) == "满足"
    with pytest.raises(ValueError):
        verify(built, candidate(built, "sku", text_index=5, value="F-APPLE", unit=""))


def test_confirmed_sku_anchor_is_not_itself_an_unconditional_supplier_declaration():
    built = sample(title_text="非本次供货 F-APPLE")
    fact = verify(built, candidate(built, "sku", text_index=0, value="F-APPLE", unit=""))
    assert fact["ambiguous"] and status(built, fact) == "待人工确认"


def test_calendar_display_prefix_and_delivery_verb_keep_original_basis():
    built = sample()
    fact = verify(built, candidate(built, "delivery", text_index=2, value="2", unit="个工作日"))
    assert not fact["ambiguous"] and fact["calendar"] == "working_days" and status(built, fact) == "满足"
    other = verify(built, candidate(built, "delivery", text_index=3, value="2", unit="个自然日"))
    assert other["calendar"] == "natural_days" and status(built, other) == "待人工确认"


def test_explicit_package_mass_does_not_change_the_committed_count():
    built = sample()
    body = candidate(built, "quantity", text_index=1)
    fact = verify(built, body)
    assert not fact["ambiguous"] and status(built, fact) == "满足" and fact["quote"] == body["quote"]


def test_money_metric_alias_keeps_the_full_conflicting_tax_source():
    built = sample()
    body = candidate(built, "price", text_index=4, value="48", unit="元/箱")
    fact = verify(built, body)
    assert fact["quote"] == body["quote"] and status(built, fact) == "资料冲突"


@pytest.mark.parametrize("tail", ["如果发票说明写单价含税则调整", "历史发票说明写单价含税"])
def test_conditional_or_historical_tax_note_is_not_a_current_tax_conflict(tail):
    built = sample(price_text="苹果单价 48 元/箱，不含税；" + tail + "。")
    body = candidate(built, "price", text_index=4, value="48", unit="元/箱")
    fact = verify(built, body)
    assert not fact["tax_conflict"] and status(built, fact) == "待人工确认"


@pytest.mark.parametrize("prefix", ["上次苹果", "旧报价苹果", "假设苹果"])
def test_only_the_current_item_price_can_form_an_inline_tax_conflict(prefix):
    built = sample(price_text=prefix + "单价 48 元/箱，不含税；随附发票说明却写单价含税。")
    fact = verify(built, candidate(built, "price", text_index=4, value="48", unit="元/箱"))
    assert not fact["tax_conflict"] and status(built, fact) == "待人工确认"


def test_derived_context_survives_agent_cache_and_report_revalidation():
    built = sample()
    body = candidate(built, "quantity", ["C2", "D2"])

    class Provider:
        context_window = 32768

        def decide(self, messages, tools, **options):
            return call("review_checklist", {})

        def extract(self, messages, schema, **options):
            data = json.loads(messages[-1].content)
            assert data.get("table_headers")
            return call(schema["function"]["name"], {"facts": [body]})

    cache = {}
    first = DynamicAgent(built[1], Provider(), built[0], item_bindings=built[2],
        cache_save=lambda key, fingerprint, raw: cache.update({(key, fingerprint): deepcopy(raw)})).ask("正式审查", operation="review")
    assert first["status"] == "completed", first
    assert first["payload"]["facts"][0]["context_sources"]

    class CacheOnly(Provider):
        def extract(self, messages, schema, **options):
            raise AssertionError("existing cache/report must be revalidated without extracting again")

    cached = DynamicAgent(built[1], CacheOnly(), built[0], item_bindings=built[2],
        cache_load=lambda key, fingerprint: cache.get((key, fingerprint))).ask("正式审查", operation="review")
    assert cached["status"] == "completed" and cached["payload"]["facts"] == first["payload"]["facts"]
    class Readback(CacheOnly):
        def decide(self, messages, tools, **options):
            return call("get_checklist", {})

    replay = DynamicAgent(built[1], Readback(), built[0], item_bindings=built[2],
        previous_payload=first["payload"]).ask("读取已有正式审查", operation="review")
    assert replay["status"] == "completed" and replay["payload"]["checks"] == first["payload"]["checks"]


def test_one_repair_can_move_labelled_row_context_out_of_the_primary_count_quote():
    # Captured model output used supplier/SKU/quantity/unit, despite explicit
    # quantity/unit columns. The context must survive the narrower main quote.
    built = sample()
    original = candidate(built, "quantity", ["A2", "B2", "C2", "D2"])
    context = review_bindings(built[2], built[0], built[1])
    with pytest.raises(ValueError, match="fact_criterion"):
        verify(built, original)
    projected = _anchor_repair_fact(original, built[0], built[1], "A", context, BINDING_RULE_VERSION)
    fact = verify(built, projected)
    assert projected["quote"] == "30 箱" and not fact["ambiguous"]
    assert set(original["evidence_refs"]) <= set(fact_source_refs(fact))


@pytest.mark.parametrize("change", ["other_row", "wrong_value"])
def test_row_context_repair_cannot_move_a_quantity_or_substitute_a_value(change):
    built = sample(extra_row=True)
    body = candidate(built, "quantity", ["A2", "B2", "C2", "D3"] if change == "other_row"
                     else ["A2", "B2", "C2", "D2"], value="999" if change == "wrong_value" else "30")
    with pytest.raises(ValueError):
        _anchor_repair_fact(body, built[0], built[1], "A", review_bindings(built[2], built[0], built[1]), BINDING_RULE_VERSION)


def test_count_context_repair_still_preserves_an_unresolved_row_qualification():
    built = sample(note="数量30箱为最小起订量")
    body = candidate(built, "quantity", ["A2", "B2", "C2", "D2"])
    projected = _anchor_repair_fact(body, built[0], built[1], "A", review_bindings(built[2], built[0], built[1]), BINDING_RULE_VERSION)
    fact = verify(built, projected)
    assert fact["ambiguous"] and status(built, fact) == "待人工确认"
    assert next(b.evidence_id for b in built[1].blocks if b.text == "数量30箱为最小起订量") in fact_source_refs(fact)


def test_agent_offers_only_one_source_preserving_row_context_repair():
    built = sample()
    original = candidate(built, "quantity", ["A2", "B2", "C2", "D2"])
    corrected = candidate(built, "quantity", ["C2", "D2"])

    class Provider:
        context_window = 32768
        calls = 0

        def decide(self, messages, tools, **options):
            return call("review_checklist", {})

        def extract(self, messages, schema, **options):
            self.calls += 1
            return call(schema["function"]["name"], {"facts": [original if self.calls == 1 else corrected]})

    provider = Provider()
    result = DynamicAgent(built[1], provider, built[0], item_bindings=built[2]).ask("正式审查", operation="review")
    assert result["status"] == "completed", result["error"]
    assert provider.calls == 2
    fact = result["payload"]["facts"][0]
    assert set(original["evidence_refs"]) <= set(fact_source_refs(fact))


def test_v20_original_fact_and_manifest_identities_remain_frozen():
    built = sample(quantity_name="交付数量")
    fact = verify(built, candidate(built, "quantity", text_index=1), "dynamic-rules-v20")
    plan, complete = review_plan(built[1], built[0], rule_version="dynamic-rules-v20", item_bindings=built[2])
    actual = digest({"fact": fact, "complete": complete, "manifest": [m for _, _, m in plan["A"]]})
    path = Path(__file__).resolve().parents[2] / "evals/cases/p8-v20-source-identities.json"
    assert actual == json.loads(path.read_text(encoding="utf-8"))["identity"]
