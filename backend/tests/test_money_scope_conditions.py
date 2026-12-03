"""A sole price must not bypass the conditions checked for repeated prices."""

import pytest

from backend.app.agent.dynamic import render_review
from backend.app.criteria.facts import (
    BINDING_RULE_VERSION,
    fact_source_refs,
    revalidate_fact,
)
from backend.app.evidence.models import Document
from backend.app.evidence.repository import EvidenceRepository
from backend.app.parsing import EvidenceBlock, ParseResult
from backend.tests.test_bound_enum_headers import checks, verify
from backend.tests.test_money_consistency import prices
from backend.tests.test_money_sources import rebuild, sample


@pytest.mark.parametrize("note", ["订单满100箱时生效", "另收运费", "结算按另行通知执行"])
def test_single_price_keeps_unknown_condition_and_its_source(note):
    built, body = sample(extra=[("A10", "备注"), ("B10", note)])
    fact = verify(built, body)
    result = checks(built, [fact])[0]
    assert (result["business_status"], result["reason_code"]) == ("待人工确认", "money_price_scope_unclear")
    note_ref = next(b.evidence_id for b in built[1].blocks if b.text == note)
    assert note_ref in fact_source_refs(fact) and note_ref in result["reason_evidence_refs"]
    assert fact["value"] == "25" and fact["unit"] == "元/箱"
    answer = render_review([result], complete=True, repo=built[1])
    assert "报价适用条件尚未核实" in answer and note in answer
    assert revalidate_fact(fact, built[0], built[1], "A", rule_version=BINDING_RULE_VERSION,
                           item_bindings=built[2]) == fact
    old = verify(built, body, version="dynamic-rules-v17")
    assert checks(built, [old], version="dynamic-rules-v17")[0]["business_status"] == "满足"
    assert note_ref not in fact_source_refs(old)


@pytest.mark.parametrize("note", ["备注：满100台才生效", "结算按另行通知执行"])
def test_repeated_prices_point_to_the_unknown_condition_too(note):
    built, body = prices(extra=[note])
    fact = verify(built, body)
    result = checks(built, [fact])[0]
    assert result["business_status"] == "待人工确认"
    note_ref = next(b.evidence_id for b in built[1].blocks if b.text == note)
    assert note_ref in fact_source_refs(fact) and note_ref in result["reason_evidence_refs"]


@pytest.mark.parametrize("value,status", [("25", "满足"), ("26", "不满足")])
def test_plain_single_price_still_uses_the_threshold(value, status):
    built, body = sample(value=value)
    fact = verify(built, body)
    assert checks(built, [fact])[0]["business_status"] == status
    assert not fact["price_sources"]


@pytest.mark.parametrize(("title", "supplier_line", "registration", "notes", "blocked"), [
    ("报价单", "供应商：甲公司", "甲公司", [], None),
    ("采购与供货资料（合成）", "供应商:甲公司", "甲公司", [], None),
    ("报价单（以电话为准）", "供应商：甲公司", "甲公司", [], "报价单（以电话为准）"),
    ("报价单", "供应商：乙公司", "甲公司", [], "供应商：乙公司"),
    ("报价单", "供应商：甲公司（另收运费）", "甲公司", [], "供应商：甲公司（另收运费）"),
    ("报价单", "供应商：甲公司", "甲公司", ["满100箱才生效"], "满100箱才生效"),
    ("报价单", "供应商：甲公司（另收运费）", "甲公司（另收运费）", [], "供应商：甲公司（另收运费）"),
    ("报价单", "供应商：甲公司满100箱才生效", "甲公司满100箱才生效", [], "供应商：甲公司满100箱才生效"),
], ids=["plain-title", "document-type-title", "qualified-title", "other-supplier", "qualified-field", "business-note",
        "registered-freight-note", "registered-order-terms"])
def test_single_page_pdf_price_only_accepts_proven_document_metadata(title, supplier_line, registration, notes, blocked):
    (definition, _, _), _ = sample()
    texts = [title, "样品", "不含税单价25元/箱", supplier_line, *notes]
    blocks = []
    for index, text in enumerate(texts):
        top = 0.05 + index * 0.1
        blocks.append(EvidenceBlock(str(index), "quote", text, page_idx=0, bbox=(0.1, top, 0.4, top + 0.02)))
    parsed = ParseResult("quote", "parser", "complete", tuple(blocks), total_pages=1, processed_pages=(0,))
    repo = EvidenceRepository("case", 1, [Document("quote", "a" * 64, "quote", "A", None, parsed)],
                              supplier_names={"A": registration})
    built, body = rebuild(definition, repo, [{
        "document_id": "quote", "source_sha256": "a" * 64, "parser_version": "parser", "item_id": "sample",
        "selector": {"kind": "whole"}, "single_item_confirmed": True, "identifier_class": "category",
        "anchor": {"evidence_refs": [repo.blocks[1].evidence_id], "quote": "样品"},
    }])
    fact = verify(built, body)
    result = checks(built, [fact])[0]
    if blocked is None:
        assert result["business_status"] == "满足"
        assert not fact["price_sources"]
        assert result["evidence_refs"] == body["evidence_refs"]
        legacy = verify(built, body, version="dynamic-rules-v28")
        assert legacy["price_scope_state"] == "unclear"
        assert legacy["price_sources"][0]["quote"] == title
    else:
        assert result["business_status"] == "待人工确认"
        assert result["reason_code"] == "money_price_scope_unclear"
        assert fact["price_sources"][0]["quote"] == blocked


def test_only_first_blocking_statement_is_cited_as_an_example():
    built, body = sample(extra=[("A10", "备注"), ("B10", "另收运费"),
                               ("A11", "其他说明"), ("B11", "结算另议")])
    fact = verify(built, body)
    assert checks(built, [fact])[0]["business_status"] == "待人工确认"
    assert len(fact["price_sources"]) == 1
    assert fact["price_sources"][0]["quote"] == "备注 另收运费"


@pytest.mark.parametrize("cell,note", [("D6", "另收运费"), ("E6", "结算按另行通知执行")])
def test_main_price_refs_cannot_hide_a_condition_in_an_unselected_same_row_cell(cell, note):
    built, body = sample(price="单价", tax="不含税", extra=[(cell, note)])
    fact = verify(built, body)
    assert checks(built, [fact])[0]["business_status"] == "待人工确认"
    note_ref = next(b.evidence_id for b in built[1].blocks if b.cell == cell)
    assert note_ref in fact_source_refs(fact)
    assert revalidate_fact(fact, built[0], built[1], "A", rule_version=BINDING_RULE_VERSION,
                           item_bindings=built[2]) == fact
    old = verify(built, body, version="dynamic-rules-v17")
    assert checks(built, [old], version="dynamic-rules-v17")[0]["business_status"] == "满足"
