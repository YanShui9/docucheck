"""Regressions for the two November 23 captured candidate batches."""

import pytest

from backend.app.agent.dynamic import DynamicAgent
from backend.app.criteria.facts import BINDING_RULE_VERSION
from backend.tests.test_bound_enum_headers import candidate, checks, source, verify
from backend.tests.test_dynamic_agent import call
from backend.tests.test_item_binding_review import Provider


def test_manual_sentence_ending_preserves_exact_source_and_manual_decision():
    built = source("装订试样", {"type": "manual", "instruction": "采购员实物确认"},
                   [("A6", "装订试样"), ("B6", "需采购员实物确认。")])
    body = candidate(built[1], "需采购员实物确认。")
    with pytest.raises(ValueError, match="fact_value"):
        verify(built, body, version="dynamic-rules-v30")
    fact = verify(built, body)
    assert fact["quote"] == body["quote"] and fact["evidence_refs"] == body["evidence_refs"]
    assert checks(built, [fact])[0]["business_status"] == "待人工确认"
    with pytest.raises(ValueError, match="fact_value"):
        verify(built, body | {"value": "已经实物确认。"})


@pytest.mark.parametrize(("version", "refusal", "total", "extra", "expected"), [
    (BINDING_RULE_VERSION, "本次不报价。", "180元。", [], "completed"),
    ("dynamic-rules-v30", "本次不报价。", "180元。", [], "partial"),
    (BINDING_RULE_VERSION, "待定", "180元。", [], "partial"),
    (BINDING_RULE_VERSION, "本次不报价。", "180元，另报单价30元。", [], "partial"),
    (BINDING_RULE_VERSION, "本次不报价。", "180元。", [("C7", "含本次单价")], "partial"),
    (BINDING_RULE_VERSION, "本次不报价。", "180元。", [("C6", "数量足够时另报")], "partial"),
])
def test_reference_total_candidate_with_separate_unit_price_decline(version, refusal, total, extra, expected):
    built = source("含税单价", {"type": "money", "operator": "lte", "value": "36",
                              "currency": "CNY", "per_unit": "个", "tax_basis": "included"},
                   [("A6", "单价"), ("B6", refusal), ("A7", "包装总价参考"), ("B7", total), *extra])
    wrong = candidate(built[1], "180", unit="元", indices=[3, 4])

    class ReferencePrice(Provider):
        def extract(self, messages, schema, **options):
            return call("DynamicFactCandidates", {"facts": [wrong]})

    agent = DynamicAgent(built[1], ReferencePrice(), built[0], item_bindings=built[2])
    agent.rule_version = version
    result = agent.ask("审查", operation="review")
    assert result["status"] == expected
    assert result["payload"]["facts"] == []
    if expected == "completed":
        check = result["payload"]["checks"][0]
        assert check["is_formal"] and check["business_status"] == "证据不足"


@pytest.mark.parametrize(("packing", "total", "extra", "status"), [
    ("每箱5个。", "180元。", [], "满足"),
    ("每箱5个起订。", "180元。", [], "待人工确认"),
    ("每箱5个。", "180元，按箱结算。", [], "待人工确认"),
    ("每箱5个。", "180元。", [("C8", "另收包装费")], "待人工确认"),
])
def test_full_packaging_rows_beside_an_explicit_per_piece_price(packing, total, extra, status):
    built = source("含税单价", {"type": "money", "operator": "lte", "value": "36",
                              "currency": "CNY", "per_unit": "个", "tax_basis": "included"},
                   [("A6", "单价"), ("B6", "32元/个，含税。"), ("A7", "装箱方式"), ("B7", packing),
                    ("A8", "包装总价参考"), ("B8", total), *extra])
    body = candidate(built[1], "32", unit="元/个", indices=[1, 2])
    fact = verify(built, body)
    assert checks(built, [fact])[0]["business_status"] == status
    assert fact["value"] == "32" and fact["evidence_refs"] == body["evidence_refs"]
    old = verify(built, body, version="dynamic-rules-v30")
    assert checks(built, [old], "dynamic-rules-v30")[0]["business_status"] == "待人工确认"


@pytest.mark.parametrize("missing_cell", ["A6", "B6"])
def test_reference_total_cannot_use_decline_from_outside_extraction_batch(missing_cell):
    from backend.app.criteria.facts import FactCandidate, review_bindings
    from backend.app.criteria.source_context import explicit_unquoted_source

    definition, repo, frozen = source("含税单价", {"type": "money", "operator": "lte", "value": "36",
                                     "currency": "CNY", "per_unit": "个", "tax_basis": "included"},
                                    [("A6", "单价"), ("B6", "本次不报价。"),
                                     ("A7", "包装总价参考"), ("B7", "180元。")])
    body = FactCandidate.model_validate(candidate(repo, "180", unit="元", indices=[3, 4]))
    entry = review_bindings(frozen, definition, repo).bindings.assert_fact_scope("sample", body.evidence_refs, "A")
    allowed = {b.evidence_id for b in repo.blocks if b.cell != missing_cell}
    assert explicit_unquoted_source(repo, body, definition.criteria[0], definition.items[0], entry,
                                    allow_decline=True, batch_refs=allowed) is None

    # A lone value cell cannot silently borrow the unit-price label across batches.
    if missing_cell == "A6":
        body = FactCandidate.model_validate(candidate(repo, "本次不报价。", indices=[2]))
        assert explicit_unquoted_source(repo, body, definition.criteria[0], definition.items[0], entry,
                                        allow_decline=True, batch_refs=allowed) is None


@pytest.mark.parametrize(("extra", "status"), [([], "满足"), ([("C6", "另收包装费")], "待人工确认")])
def test_single_price_cell_with_packaging_preserves_primary_quote(extra, status):
    built = source("含税单价", {"type": "money", "operator": "lte", "value": "36",
                              "currency": "CNY", "per_unit": "个", "tax_basis": "included"},
                   [("A6", "单价"), ("B6", "32元/个，含税。"), ("A7", "装箱方式"), ("B7", "每箱5个。"),
                    ("A8", "包装总价参考"), ("B8", "180元。"), *extra])
    body = candidate(built[1], "32", unit="元/个", indices=[2])
    if extra:
        with pytest.raises(ValueError, match="fact_criterion"):
            verify(built, body)
        return
    assert checks(built, [verify(built, body, version="dynamic-rules-v31")],
                  "dynamic-rules-v31")[0]["business_status"] == "待人工确认"
    fact = verify(built, body)
    assert checks(built, [fact])[0]["business_status"] == status
    assert fact["quote"] == body["quote"] and fact["evidence_refs"] == body["evidence_refs"]
    assert fact["context_sources"][0]["evidence_refs"] == [b.evidence_id for b in built[1].blocks[1:3]]
