"""Operator-confirmed names identify a product, never its business qualifiers."""

from copy import deepcopy

import pytest

from backend.app.agent.dynamic import _extraction_messages, review_plan
from backend.app.criteria.item_bindings import (
    ItemBindingEntry,
    review_bindings,
    validate_bindings,
)
from backend.app.evidence.repository import digest
from backend.tests.test_bound_source_context import candidate, sample, status, verify


def with_name(built, name="苹果", **changes):
    definition, repo, frozen = built
    fields = set(ItemBindingEntry.model_fields) | {"source_name"}
    entries = [{k: v for k, v in entry.items() if k in fields} for entry in frozen["payload"]["entries"]]
    pdf = next(entry for entry in entries if entry["document_id"] == "pdf")
    pdf.update(source_name=name, **changes)
    payload = deepcopy(frozen["payload"])
    payload["entries"] = validate_bindings(entries, definition, repo).payload()
    return definition, repo, {**frozen, "version_id": "names-confirmed", "payload": payload, "digest": digest(payload)}


def test_omitted_source_name_preserves_legacy_payload_including_other_null_fields():
    built = sample()
    old = built[2]["payload"]["entries"][0]
    request = {k: v for k, v in old.items() if k in ItemBindingEntry.model_fields}
    assert ItemBindingEntry.model_validate({**request, "source_name": None}).model_dump(mode="json") == request
    assert review_bindings(built[2], built[0], built[1]).bindings.payload() == built[2]["payload"]["entries"]


@pytest.mark.parametrize("changes", [{"identifier_class": "unknown"}, {"identifier_class": "category"}])
def test_source_name_requires_confirmed_sku_relation(changes):
    with pytest.raises(ValueError, match="item_binding_source_name"):
        with_name(sample(), **changes)


def test_source_name_must_be_literal_inside_its_selected_range():
    with pytest.raises(ValueError, match="item_binding_source_name"):
        with_name(sample(), "甜橙")


def test_overlapping_same_owner_ranges_cannot_choose_different_names_by_sort_order():
    built = with_name(sample())
    entries = [{k: v for k, v in e.items() if k in ItemBindingEntry.model_fields}
               for e in built[2]["payload"]["entries"]]
    duplicate = deepcopy(next(e for e in entries if e["document_id"] == "pdf"))
    duplicate.pop("source_name")
    with pytest.raises(ValueError, match="item_binding_overlap"):
        validate_bindings([*entries, duplicate], built[0], built[1])


def test_confirmed_name_allows_literal_count_without_a_matching_display_label():
    built = with_name(sample(quantity_text="苹果 30 箱，每箱 6 千克。"))
    fact = verify(built, candidate(built, "quantity", text_index=1), "dynamic-rules-v23")
    assert fact["value"] == "30" and fact["unit"] == "箱"
    assert fact["applicable"] and not fact["ambiguous"]
    assert status(built, fact) == "满足"
    assert fact["item_binding_entry_digest"] in {
        digest(e) for e in built[2]["payload"]["entries"] if e.get("source_name") == "苹果"}


@pytest.mark.parametrize("text,name", [
    ("库存苹果 30 箱，每箱 6 千克。", "苹果"),
    ("库存苹果 30 箱，每箱 6 千克。", "库存苹果"),
    ("上次苹果 30 箱，每箱 6 千克。", "苹果"),
    ("苹果最小起订量 30 箱，每箱 6 千克。", "苹果"),
    ("若付款，苹果 30 箱，每箱 6 千克。", "苹果"),
    ("苹果不足 30 箱，每箱 6 千克。", "苹果"),
    ("苹果 180 千克，按总重量交付；未列箱数。", "苹果"),
    ("不是苹果 30 箱，每箱 6 千克。", "不是苹果"),
    ("非苹果 30 箱，每箱 6 千克。", "非苹果"),
    ("30 箱，每箱 6 千克。", "箱"),
    ("假设苹果 30 箱，每箱 6 千克。", "假设苹果"),
])
def test_confirmed_identity_never_erases_stock_history_conditions_or_units(text, name):
    built = with_name(sample(quantity_text=text), name)
    unit, value = ("千克", "180") if "180" in text else ("箱", "30")
    fact = verify(built, candidate(built, "quantity", text_index=1, value=value, unit=unit), "dynamic-rules-v23")
    assert status(built, fact) == "待人工确认"
    assert fact["quote"] == text


def test_confirmed_name_enables_only_unconditional_same_price_tax_conflict():
    built = with_name(sample())
    fact = verify(built, candidate(built, "price", text_index=4, value="48", unit="元/箱"), "dynamic-rules-v23")
    assert fact["tax_conflict"] and status(built, fact) == "资料冲突"


@pytest.mark.parametrize("text", [
    "苹果单价 48 元/箱，不含税；如果开具发票则单价含税。",
    "苹果单价 48 元/箱，不含税；历史发票写单价含税。",
])
def test_confirmed_name_does_not_make_conditional_or_historical_tax_a_conflict(text):
    built = with_name(sample(price_text=text))
    fact = verify(built, candidate(built, "price", text_index=4, value="48", unit="元/箱"), "dynamic-rules-v23")
    assert not fact["tax_conflict"] and status(built, fact) == "待人工确认"


@pytest.mark.parametrize("name", ["非苹果", "上次苹果", "旧报价苹果", "假设苹果"])
def test_confirmed_name_cannot_swallow_a_qualified_price_subject(name):
    built = with_name(sample(price_text=name + "单价 48 元/箱，不含税；随附发票说明却写单价含税。"), name)
    fact = verify(built, candidate(built, "price", text_index=4, value="48", unit="元/箱"), "dynamic-rules-v23")
    assert not fact["tax_conflict"] and status(built, fact) == "待人工确认"


def test_no_confirmation_stays_manual_and_old_rule_cannot_silently_consume_it():
    old = sample(quantity_text="苹果 30 箱，每箱 6 千克。")
    for version in ("dynamic-rules-v22", "dynamic-rules-v23"):
        fact = verify(old, candidate(old, "quantity", text_index=1), version)
        assert status(old, fact) == "待人工确认"
    confirmed = with_name(old)
    with pytest.raises(ValueError, match="item_binding_source_name_rule"):
        verify(confirmed, candidate(confirmed, "quantity", text_index=1), "dynamic-rules-v22")


def test_extraction_receives_the_confirmed_name_only_for_its_own_range():
    built = with_name(sample())
    plan, _ = review_plan(built[1], built[0], rule_version="dynamic-rules-v23", item_bindings=built[2])
    anchors = [a for _, data, _ in plan["A"] for a in data["item_attribution"]]
    assert next(a for a in anchors if a["document_id"] == "pdf")["source_name"] == "苹果"
    assert "source_name" not in next(a for a in anchors if a["document_id"] == "table")
    assert "source_name" in _extraction_messages(plan["A"][0][1], bound=True, rule_version="dynamic-rules-v23")[0].content
