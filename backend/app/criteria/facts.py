"""Verified dynamic facts and finite Decimal rules, independent of fixed fields."""

import re
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ..evidence.models import ScopedEvidence
from ..evidence.repository import EvidenceRepository, digest
from .item_bindings import (
    ReviewBindings,
    assert_binding_rule,
    binding_identity,
    explicit_skus,
    identity_negated,
    review_bindings,
    unresolved_buyer_specification,
    unsupported_sku_declaration,
)
from .models import (
    ChecklistDefinition,
    Contract,
    Criterion,
    EvidenceContext,
    Identifier,
    Label,
    ProcurementItem,
)
from .money_sources import money_tax_sources
from .source_context import (
    column_value_source,
    comparison_source,
    confirmed_name_count_source,
    confirmed_source_name,
    corroborated_count_source,
    inline_tax_conflict,
    labelled_value_source,
    metric_alias_clause,
    metric_labels,
    projected_source,
    table_price_source,
)
from .validation import (
    COMPLEX,
    NUMBER_PATTERN,
    canonical_start_event,
    compact,
    count_metric_labels,
    duration_calendar,
    duration_measurements,
    duration_start_events,
    duration_unit_calendar,
    enum_choices,
    item_supported,
    mentions,
    metric_clause,
    money_basis,
    negated,
    number_pairs,
    rule_supported,
    source_comparator,
    source_span,
    strict_source_comparator,
)

RULE_VERSION = "dynamic-rules-v7"
BINDING_RULE_VERSION = "dynamic-rules-v32"
BINDING_RULE_VERSIONS = {"dynamic-rules-v4", "dynamic-rules-v5", "dynamic-rules-v6", "dynamic-rules-v8",
                         "dynamic-rules-v9", "dynamic-rules-v10", "dynamic-rules-v11", "dynamic-rules-v12", "dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25",
                         "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", BINDING_RULE_VERSION}
SUPPORTED_RULE_VERSIONS = {"dynamic-rules-v1", "dynamic-rules-v2", "dynamic-rules-v3", RULE_VERSION, *BINDING_RULE_VERSIONS}
STRICT_NUMERIC_VERSIONS = {RULE_VERSION, "dynamic-rules-v8", "dynamic-rules-v9", "dynamic-rules-v10",
                           "dynamic-rules-v11", "dynamic-rules-v12", "dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", BINDING_RULE_VERSION}
NORMALIZED_START_VERSIONS = {"dynamic-rules-v5", "dynamic-rules-v6", *STRICT_NUMERIC_VERSIONS}
_VALUE_NUMBER = re.compile(r"^-?\d{1,12}(?:\.\d{1,6})?$")
_UNCERTAIN = re.compile(r"最大|最高|最多支持|支持扩展|参考|宣传|另一型号|其他型号|"
                        r"不属于本次|次日|翌日|next day", re.IGNORECASE)
_PRESENCE_PROSPECTIVE = re.compile(
    r"(?:将(?:会|来)?|会|待|拟|计划|准备|预计|未来|后续|稍后|届时|承诺(?:将|会)?)"
    r"(?:[于在][^，。；;\n]{1,30})?\s*(?:再)?(?:提供|提交|补交|补齐|补充|出具|附上)|"
    r"(?:中标|签约|合同签订|下单|付款|交货|交付|到货|验收)[^，。；;\n]{0,12}(?:后|时)"
    r"\s*(?:再)?(?:提供|提交|补交|补齐|补充|出具|附上)|"
    r"(?:提供|提交|出具)时间(?:为|是|[:：])?[^，。；;\n]{0,12}(?:后|时)")


class FactCandidate(Contract):
    criterion_id: Identifier
    item_id: Identifier
    supplier: Label
    value: Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")] | bool = Field(
        description='按指标rule.type：numeric/money/duration用数字字符串；presence用JSON布尔值；'
                    'enum用原文实际选项字符串（允许不在买方选项中）；manual用指标名称所在分句中的完整事实描述，保留否定/条件/备选，'
                    '完整行/原文块及限定仍保留在quote，不填写审查结论。')
    unit: str = Field(max_length=120, description='numeric/money/duration保留原文单位，'
                     '例如元/箱而非CNY；enum/presence必须为空字符串；manual抽取使用空字符串。')
    evidence_refs: list[str] = Field(min_length=1, max_length=4)
    quote: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    calendar: Literal["natural_days", "working_days", "months"] | None = None
    start_event: Label | None = None
    currency: Literal["CNY", "USD", "EUR"] | None = None
    per_unit: Label | None = None
    tax_basis: Literal["included", "excluded", "unspecified"] | None = None

    @model_validator(mode="after")
    def refs_unique(self):
        if (len(set(self.evidence_refs)) != len(self.evidence_refs)
                or any(not ref.strip() or len(ref) > 64 for ref in self.evidence_refs)):
            raise ValueError("invalid_fact_refs")
        if self.unit != self.unit.strip():
            raise ValueError("invalid_fact_unit")
        return self


class MaterialFactCandidate(FactCandidate):
    """Optional material provenance; each context remains an independent span."""

    material_sources: list[EvidenceContext] = Field(min_length=1, max_length=4)


def fact_candidate_data(fact: dict) -> dict:
    """Strip server metadata while preserving an explicitly supplied source list."""
    return {key: fact[key] for key in MaterialFactCandidate.model_fields if key in fact}


def fact_source_groups(value: dict | FactCandidate) -> list[tuple[str, ...]]:
    """Return each source group's identity, without turning groups into a quote."""
    data = value.model_dump(mode="json") if isinstance(value, FactCandidate) else value
    return [tuple(sorted(group["evidence_refs"]))
            for group in [data, *data.get("material_sources", []), *data.get("context_sources", []), *data.get("tax_sources", []),
                          *data.get("price_sources", [])]]


def fact_source_refs(value: dict | FactCandidate) -> list[str]:
    """All cited original blocks, in main/source-group order without duplicates."""
    data = value.model_dump(mode="json") if isinstance(value, FactCandidate) else value
    return list(dict.fromkeys(ref for group in [data, *data.get("material_sources", []), *data.get("context_sources", []), *data.get("tax_sources", []),
                                               *data.get("price_sources", [])]
                              for ref in group["evidence_refs"]))


def _definition(definition):
    return (definition if isinstance(definition, ChecklistDefinition)
            else ChecklistDefinition.model_validate(definition))


def _criterion(definition, criterion_id, item_id):
    criterion = next((c for c in definition.criteria if c.criterion_id == criterion_id), None)
    if criterion is None:
        raise ValueError("unknown_criterion")
    item = next((i for i in definition.items if i.item_id == item_id), None)
    if item is None or criterion.item_id != item_id:
        raise ValueError("unknown_item")
    return criterion, item


def _fact_clause(text: str, criterion: Criterion, item: ProcurementItem, *, model: str | None,
                 multi_item: bool, bound_aliases=False, money_aliases_v13=False, count_aliases=False,
                 source_context=False) -> str:
    # Current bound money facts must retain their full source basis even when
    # the display label matches literally. Older rule identities stay frozen.
    if (bound_aliases and criterion.rule.type == "money"
            and re.search(r"预算|平均|总价|总额|参考|指导|建议", text)):
        raise ValueError("fact_criterion")
    clause = metric_clause(text, criterion.name)
    if clause is None and bound_aliases:
        # Finite display aliases only, after the server has validated this
        # item's source range. Never infer a metric from its type or value.
        label = criterion.name.removeprefix(item.name).strip()
        aliases = (("采购数量", "数量") if (label in {"数量", "采购数量"} or label == getattr(criterion.rule, "unit", "") + "数") and criterion.rule.type == "numeric" else
                   ("含税单价", "采购单价", "单价") if label in {
                       "含税单价", "采购单价", "单价", "含税单价上限", "采购单价上限", "单价上限"}
                   and criterion.rule.type == "money" else ())
        if (money_aliases_v13 and criterion.rule.type == "money" and label in {
                "单价", "采购单价", "含税单价", "不含税单价", "未含税单价", "税前单价",
                "单价上限", "采购单价上限", "含税单价上限", "不含税单价上限", "未含税单价上限", "税前单价上限"}):
            aliases = ("不含税单价", "未含税单价", "税前单价", "含税单价", "采购单价", "单价")
        if count_aliases and criterion.rule.type == "numeric":
            aliases = count_metric_labels(criterion, item)
        matches = {matched for name in aliases if (matched := metric_clause(text, name)) is not None
                   and re.match(rf"^\s*{re.escape(name)}\s*[:：=]?\s*"
                                r"(?:(?:至少|至多|不超过|不低于|不少于|最多|最少)\s*)?"
                                 r"(?:(?:人民币|CNY|￥|¥)\s*)?-?\d",
                                 matched.strip().removeprefix(item.name).lstrip(" :：,，;；"))
                   # Qualifiers may follow a comma/newline outside the metric
                   # fragment. Keep the complete verified source span in scope.
                   and not re.search(r"预算|平均|总价|总额|参考|指导|建议", text)}
        if len(matches) == 1:
            clause = matches.pop()
    if clause is None and source_context:
        clause = metric_alias_clause(text, criterion, item)
    if clause is None:
        raise ValueError("fact_criterion")
    if multi_item and not item_supported(clause, item, model=model):
        raise ValueError("fact_item")
    return clause


def _presence_value(text: str, description: str) -> bool:
    if not mentions(text, description):
        raise ValueError("fact_value")
    return not negated(text, description)


def _bound_enum_clause(blocks: list[ScopedEvidence], criterion: Criterion, clause: str) -> str:
    """Ignore only repeated pure prefix headers in an already verified cell span."""
    name = compact(criterion.name)
    if (len(blocks) < 2 or any(compact(block.text) != name for block in blocks[:-1])
            or re.search(r"未|不|非|无|缺|没|禁|拒|否|除|免|避|淘汰", name)
            or any(mentions(name, value) for value in criterion.rule.values)):
        return clause
    value_text = blocks[-1].text
    if not compact(value_text).startswith(name):
        return clause
    value_clause = metric_clause(value_text, criterion.name)
    # Keep the entire value cell; a metric fragment cannot hide qualifications.
    if value_clause is None or compact(value_clause) != compact(value_text):
        return clause
    return value_clause


def validate_fact(candidate: dict | FactCandidate, definition: ChecklistDefinition | dict,
                  repo: EvidenceRepository, supplier: str, *, rule_version=RULE_VERSION,
                  item_bindings: dict | ReviewBindings | None = None) -> dict:
    if rule_version not in SUPPORTED_RULE_VERSIONS:
        raise ValueError("rule_version")
    assert_binding_rule(item_bindings, rule_version)
    legacy_duration = rule_version == "dynamic-rules-v1"
    normalize_start = rule_version in NORMALIZED_START_VERSIONS
    candidate_type = (MaterialFactCandidate if isinstance(candidate, MaterialFactCandidate)
                      or isinstance(candidate, dict) and "material_sources" in candidate else FactCandidate)
    candidate = (candidate if isinstance(candidate, candidate_type)
                 else candidate_type.model_validate(candidate))
    definition = _definition(definition)
    criterion, item = _criterion(definition, candidate.criterion_id, candidate.item_id)
    material = isinstance(candidate, MaterialFactCandidate)
    if material and (rule_version not in {"dynamic-rules-v11", "dynamic-rules-v12", "dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}
                     or criterion.rule.type != "presence"
                     or candidate.value is not True):
        raise ValueError("material_sources_rule")
    repo.assert_supplier(supplier)
    if candidate.supplier != supplier:
        raise ValueError("supplier_scope")
    bound, entry, projection = None, None, None
    if rule_version in {"dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
        if item_bindings is None:
            raise ValueError("item_binding_required")
        bound = review_bindings(item_bindings, definition, repo)
        entry = bound.bindings.assert_fact_scope(item.item_id, candidate.evidence_refs, supplier)
        if rule_version in {"dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
            projection = column_value_source(repo, candidate, criterion, item, entry, definition)
        if projection is None:
            projection = projected_source(repo, candidate, criterion, item, entry, bound)
        if projection is None and rule_version in {"dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
            projection = confirmed_name_count_source(repo, candidate, criterion, item, entry)
        if projection is None and rule_version in {"dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
            projection = (table_price_source(repo, candidate, criterion, item, entry)
                          or corroborated_count_source(repo, candidate, criterion, item, entry, bound))
        if projection is None and rule_version in {"dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
            projection = labelled_value_source(repo, candidate, criterion, item, entry)
    if projection is None:
        blocks, text = source_span(repo, candidate.evidence_refs, candidate.quote)
    else:
        blocks, text = projection["blocks"], projection["text"]
    if any(block.role not in {"quote", "spec"} or block.supplier != supplier for block in blocks):
        raise ValueError("supplier_scope")
    model = blocks[0].model
    if rule_version in BINDING_RULE_VERSIONS:
        if item_bindings is None:
            raise ValueError("item_binding_required")
        if bound is None:
            bound = review_bindings(item_bindings, definition, repo)
            entry = bound.bindings.assert_fact_scope(item.item_id, candidate.evidence_refs, supplier)
        if any(b.document_id != entry.document_id or b.source_hash != entry.source_sha256
               or b.parser_version != entry.parser_version for b in blocks):
            raise ValueError("item_binding_source_changed")
    clause = projection["clause"] if projection else _fact_clause(text, criterion, item, model=model,
                         multi_item=entry is None and len(definition.items) > 1,
                         bound_aliases=entry is not None and rule_version in {
                             "dynamic-rules-v6", "dynamic-rules-v8", "dynamic-rules-v9", "dynamic-rules-v10",
                             "dynamic-rules-v11", "dynamic-rules-v12", "dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                         money_aliases_v13=rule_version in {"dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                         count_aliases=rule_version in {"dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                         source_context=rule_version in {"dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"})
    rule = criterion.rule
    ambiguous = bool(COMPLEX.search(text) or _UNCERTAIN.search(text) or projection and projection["uncertain"])
    comparator = source_comparator(clause)
    observed = {"calendar": None, "start_event": None, "currency": None,
                "per_unit": None, "tax_basis": None}
    tax_metadata = {}
    if rule.type in {"numeric", "money", "duration"}:
        if not isinstance(candidate.value, str) or not _VALUE_NUMBER.fullmatch(candidate.value):
            raise ValueError("fact_value")
        if rule.type in {"money", "duration"} and Decimal(candidate.value) < 0:
            raise ValueError("fact_value")
        legacy_pairs = legacy_duration or rule.type != "duration"
        values = ([Decimal(projection["bare_price_value"])] if projection and "bare_price_value" in projection
                  else number_pairs(clause, candidate.unit, legacy_duration=legacy_pairs))
        if Decimal(candidate.value) not in values:
            raise ValueError("fact_value")
        ambiguous = ambiguous or len(values) != 1 or len(number_pairs(text, candidate.unit, legacy_duration=legacy_pairs)) != 1
        if rule.type == "money":
            basis_text, basis_unit = clause, candidate.unit
            if rule_version in STRICT_NUMERIC_VERSIONS:
                basis_text, basis_unit = re.sub(r"\s+", "", text), re.sub(r"\s+", "", basis_unit)
            if projection and "money_basis_text" in projection:
                basis_text = projection["money_basis_text"]
            observed["currency"], observed["per_unit"], observed["tax_basis"] = money_basis(basis_text, basis_unit)
        if rule.type == "duration":
            observed["calendar"] = duration_calendar(clause, candidate.unit, legacy_duration=legacy_duration)
            ambiguous = (ambiguous or observed["calendar"] is None
                         or len(duration_measurements(text, legacy_duration=legacy_duration)) != 1
                         or len(re.findall(NUMBER_PATTERN, clause)) != 1)
            possible = duration_start_events(clause, hints=(candidate.start_event, rule.start_event),
                                              legacy_duration=legacy_duration, normalize_start=normalize_start,
                                              terminal_delivery=rule_version in {"dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"})
            if len(possible) == 1:
                observed["start_event"] = possible[0]
            elif possible:
                ambiguous = True
        if rule_version in STRICT_NUMERIC_VERSIONS:
            comparison, source_labels = text, ()
            if rule_version in {"dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
                comparison = projection["comparison"] if projection else comparison_source(text, criterion, item)
                source_labels = metric_labels(criterion, item)
                if rule_version in {"dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} and confirmed_source_name(entry):
                    source_labels = (*source_labels, confirmed_source_name(entry))
            comparator = strict_source_comparator(comparison, criterion, item, candidate.unit, model=model,
                start_event=observed["start_event"], bound_aliases=entry is not None,
                money_aliases_v13=rule_version in {"dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                count_aliases=rule_version in {"dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                source_labels=source_labels)
            ambiguous = ambiguous or comparator == "unknown"
        if rule.type == "money" and rule_version in {"dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
            tax_metadata = money_tax_sources(
                repo, bound, entry, blocks, definition, item, observed["tax_basis"],
                quote_metadata=rule_version in {"dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                consistent_prices=rule_version in {"dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                basic_attributes=rule_version in {"dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                check_price_context=rule_version in {"dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                count_aliases=rule_version in {"dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                source_fields=rule_version in {"dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                column_headers=rule_version in {"dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                price_conflicts=rule_version in {"dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                pdf_quote_fields=rule_version in {"dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"},
                packaging_rows=rule_version in {"dynamic-rules-v31", "dynamic-rules-v32"},
                labelled_packaging_price=rule_version == "dynamic-rules-v32")
            ambiguous = ambiguous or tax_metadata["tax_scope_state"] == "unclear"
            if (rule_version in {"dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}
                    and not (projection and "bare_price_value" in projection)
                    and inline_tax_conflict(projection["clause"] if rule_version in {"dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} and projection else text, candidate.unit, item,
                        source_name=confirmed_source_name(entry) if rule_version in {"dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} else None)):
                tax_metadata["tax_conflict"] = True
            if rule_version in {"dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} and not (projection and "bare_price_value" in projection):
                for source in tax_metadata["tax_sources"]:
                    if (source["item_binding_entry_digest"] != digest(entry.payload())
                            or not set(candidate.evidence_refs) <= set(source["evidence_refs"])):
                        continue
                    _, source_text = source_span(repo, source["evidence_refs"], source["quote"])
                    if inline_tax_conflict(source_text, candidate.unit, item, source_name=confirmed_source_name(entry)):
                        tax_metadata["tax_conflict"] = True
    elif rule.type == "presence":
        if not isinstance(candidate.value, bool) or candidate.value != _presence_value(clause, rule.description):
            raise ValueError("fact_value")
        if candidate.unit:
            raise ValueError("fact_unit")
        if rule_version in {"dynamic-rules-v10", "dynamic-rules-v11", "dynamic-rules-v12", "dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} and candidate.value is True:
            ambiguous = ambiguous or bool(_PRESENCE_PROSPECTIVE.search(text))
    else:
        value = candidate.value
        if (rule_version in {"dynamic-rules-v31", "dynamic-rules-v32"} and rule.type == "manual" and isinstance(value, str)
                and value.endswith("。") and value in candidate.quote and clause.rstrip().endswith(value[:-1])):
            # metric_clause excludes the terminator. The stored value and quote retain it.
            value = value[:-1]
        if (not isinstance(value, str) or not mentions(clause, value)
                or (rule.type == "enum" and negated(clause, value))):
            raise ValueError("fact_value")
        if rule.type == "enum" and candidate.unit:
            raise ValueError("fact_unit")
        if rule.type == "enum":
            ambiguous = ambiguous or len([value for value in rule.values if mentions(text, value)]) > 1
            enum_clause = (_bound_enum_clause(blocks, criterion, clause)
                           if entry is not None and rule_version in {
                               "dynamic-rules-v9", "dynamic-rules-v10", "dynamic-rules-v11",
                               "dynamic-rules-v12", "dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} else clause)
            choices = [candidate.value] if projection and projection["enum_sku"] else enum_choices(enum_clause, criterion.name)
            ambiguous = ambiguous or choices != [candidate.value]
    for name, observed_value in observed.items():
        proposed = getattr(candidate, name)
        if normalize_start and name == "start_event":
            proposed = canonical_start_event(proposed)
        if proposed is not None and proposed != observed_value:
            raise ValueError(f"fact_{name}")
    applicable = (item_supported(clause, item, model=model)
                  and not bool(re.search(r"另一型号|其他型号|不属于本次", clause)))
    if item.specification and model and not mentions(item.specification, model):
        applicable = False
    if entry is not None and entry.identifier_class in {"category", "sku"}:
        applicable = not (identity_negated(text, item.name) or re.search(r"另一型号|其他型号|不属于本次", text))
        required = explicit_skus(item.specification, allow_bare=True)
        identity_refs = {*entry.anchor_refs, *((entry.payload().get("sku_anchor") or {}).get("evidence_refs", []))}
        identity_text = "\n".join(b.text for b in repo.read(list(identity_refs)))
        actual = explicit_skus(identity_text + "\n" + text)
        if (unsupported_sku_declaration(item.specification) or unresolved_buyer_specification(item.specification, item.name)
                or unsupported_sku_declaration(identity_text + "\n" + text)):
            applicable = False
        if required and (not entry.supplier_sku or entry.supplier_sku.casefold() not in required):
            applicable = False
        if actual and (entry.supplier_sku and actual != {entry.supplier_sku.casefold()}
                       or required and not actual <= required):
            applicable = False
        model = entry.supplier_sku
        # Unknown classification must retain the old raw model applicability.
    if projection and projection.get("unresolved_identity"):
        applicable = False
    ambiguous = ambiguous or not applicable
    canonical = candidate.model_dump(mode="json") | observed | tax_metadata
    canonical.update(evidence_refs=[block.evidence_id for block in blocks], quote=compact(candidate.quote),
                     case_id=repo.case_id, snapshot_id=repo.snapshot_id, model=model,
                     comparator=comparator, ambiguous=ambiguous, applicable=applicable)
    if projection and projection["context_sources"]:
        canonical["context_sources"] = projection["context_sources"]
    if bound is not None:
        canonical.update(bound.identity(), item_binding_entry_digest=digest(entry.payload()))
    if material:
        sources, entry_digests = [], []
        seen = set(candidate.evidence_refs)
        for source in candidate.material_sources:
            if seen.intersection(source.evidence_refs):
                raise ValueError("material_sources_overlap")
            seen.update(source.evidence_refs)
            source_blocks, source_text = source_span(repo, source.evidence_refs, source.quote)
            if any(b.role not in {"quote", "spec"} or b.supplier != supplier for b in source_blocks):
                raise ValueError("supplier_scope")
            source_entry = bound.bindings.assert_fact_scope(item.item_id, source.evidence_refs, supplier)
            if any(b.document_id != source_entry.document_id or b.source_hash != source_entry.source_sha256
                   or b.parser_version != source_entry.parser_version for b in source_blocks):
                raise ValueError("item_binding_source_changed")
            if not mentions(source_text, criterion.name):
                raise ValueError("material_source_criterion")
            required = explicit_skus(item.specification, allow_bare=True)
            actual = explicit_skus(source_text)
            if ((source_entry.supplier_sku or "").casefold() != (entry.supplier_sku or "").casefold()
                    or actual and (source_entry.supplier_sku
                                   and actual != {source_entry.supplier_sku.casefold()}
                                   or required and not actual <= required)):
                raise ValueError("material_source_item")
            source_model = source_blocks[0].model
            source_applicable = (item_supported(source_text, item, model=source_model)
                                 if source_entry.identifier_class == "unknown" else True)
            if (source_entry.identifier_class == "unknown" and item.specification and source_model
                    and not mentions(item.specification, source_model)):
                source_applicable = False
            if (identity_negated(source_text, item.name)
                    or re.search(r"另一型号|其他型号|不属于本次", source_text)
                    or unsupported_sku_declaration(source_text)):
                source_applicable = False
            canonical["ambiguous"] = canonical["ambiguous"] or not source_applicable or bool(
                COMPLEX.search(source_text) or _UNCERTAIN.search(source_text)
                or _PRESENCE_PROSPECTIVE.search(source_text)
                or negated(source_text, criterion.name) or negated(source_text, rule.description))
            sources.append({"evidence_refs": [b.evidence_id for b in source_blocks], "quote": compact(source.quote)})
            entry_digests.append(digest(source_entry.payload()))
        canonical.update(material_sources=sources, material_binding_entry_digests=entry_digests)
    return canonical | {"fact_id": digest([repo.snapshot_id, canonical])}


def revalidate_fact(fact: dict, definition: ChecklistDefinition | dict,
                    repo: EvidenceRepository, supplier: str, *, rule_version=RULE_VERSION,
                    item_bindings: dict | ReviewBindings | None = None) -> dict:
    candidate = fact_candidate_data(fact)
    verified = validate_fact(candidate, definition, repo, supplier, rule_version=rule_version,
                             item_bindings=item_bindings)
    if verified != fact:
        raise ValueError("fact_integrity")
    return verified


# Only units with an explicit physical relationship share a dimension.
_UNITS = {
    "mg": ("mass", "0.001"), "g": ("mass", "1"), "克": ("mass", "1"),
    "kg": ("mass", "1000"), "千克": ("mass", "1000"), "公斤": ("mass", "1000"),
    "斤": ("mass", "500"),
    "mm": ("length", "1"), "毫米": ("length", "1"), "cm": ("length", "10"),
    "厘米": ("length", "10"), "m": ("length", "1000"), "米": ("length", "1000"),
    "inch": ("length", "25.4"), "in": ("length", "25.4"), "英寸": ("length", "25.4"),
    "ml": ("volume", "1"), "毫升": ("volume", "1"), "l": ("volume", "1000"), "升": ("volume", "1000"),
    "mb": ("decimal_capacity", "1"), "gb": ("decimal_capacity", "1000"),
    "tb": ("decimal_capacity", "1000000"),
    "mib": ("binary_capacity", "1"), "gib": ("binary_capacity", "1024"),
    "tib": ("binary_capacity", "1048576"),
}


def _numeric(value, unit):
    if not isinstance(value, str) or not _VALUE_NUMBER.fullmatch(value):
        raise ValueError("fact_value")
    if unit.casefold() in {"mb", "gb", "tb", "mib", "gib", "tib"} and unit not in {
            "MB", "GB", "TB", "MiB", "GiB", "TiB"}:
        return Decimal(value), f"exact:{unit}"
    dimension, multiplier = _UNITS.get(unit.casefold(), (f"exact:{unit}", "1"))
    return Decimal(value) * Decimal(multiplier), dimension


def _passes(rule, actual):
    if rule.operator == "between":
        return Decimal(rule.lower) <= actual <= Decimal(rule.upper)
    required = Decimal(rule.value)
    return {"eq": actual == required, "gte": actual >= required, "lte": actual <= required,
            "gt": actual > required, "lt": actual < required}[rule.operator]


def _evaluate(criterion, item, offered, *, rule_version):
    legacy_duration = rule_version == "dynamic-rules-v1"
    normalize_start = rule_version in NORMALIZED_START_VERSIONS
    rule = criterion.rule
    if criterion.requires_manual_review or not rule_supported(criterion, item, legacy_duration=legacy_duration,
            normalize_start=normalize_start, strict_numeric=rule_version in STRICT_NUMERIC_VERSIONS):
        return "待人工确认", "requirement_manual"
    if not offered:
        return "证据不足", "supplier_fact_missing"
    if (any(not fact.get("applicable", False) for fact in offered)
            or len({fact.get("model") for fact in offered}) > 1):
        return "待人工确认", "item_model_unclear"
    try:
        if rule.type == "numeric":
            normalized = [_numeric(fact["value"], fact["unit"]) for fact in offered]
            _, dimension = _numeric(rule.value or rule.lower, rule.unit)
            if any(unit != dimension for _, unit in normalized):
                return "待人工确认", "unit_basis_mismatch"
            scale, _ = _numeric("1", rule.unit)
            actual = [value / scale for value, _ in normalized]
        elif rule.type == "money":
            if rule_version in {"dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} and any(fact.get("tax_conflict") for fact in offered):
                return "资料冲突", "money_tax_conflict"
            if rule_version in {"dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} and all(
                    fact.get("price_scope_state") == "conflict" and not fact.get("ambiguous", True) for fact in offered):
                return "资料冲突", "conflicting_supplier_values"
            if rule_version in {"dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"}:
                if any(fact.get("price_scope_state") != "resolved" for fact in offered):
                    return "待人工确认", "money_price_scope_unclear"
                if any(fact.get("tax_scope_state") != "resolved" for fact in offered):
                    return "待人工确认", "money_tax_scope_unclear"
                if any(fact.get("tax_conflict") for fact in offered):
                    return "资料冲突", "money_tax_conflict"
            if (rule.tax_basis == "unspecified" or any(
                    (fact.get("currency"), fact.get("per_unit"),
                     fact.get("effective_tax_basis") if rule_version in {"dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} else fact.get("tax_basis"))
                    != (rule.currency, rule.per_unit, rule.tax_basis) for fact in offered)):
                return "待人工确认", "money_basis_mismatch"
            actual = [Decimal(fact["value"]) for fact in offered]
        elif rule.type == "duration":
            expected_start = canonical_start_event(rule.start_event) if normalize_start else rule.start_event
            if any(duration_unit_calendar(fact.get("unit", ""), legacy_duration=legacy_duration) != rule.calendar
                   or (fact.get("calendar"), fact.get("start_event")) != (rule.calendar, expected_start)
                   for fact in offered):
                return "待人工确认", "duration_basis_mismatch"
            actual = [Decimal(fact["value"]) for fact in offered]
        else:
            actual = [fact["value"] for fact in offered]
        if len(set(actual)) > 1:
            return "资料冲突", "conflicting_supplier_values"
        if any(fact.get("ambiguous", True) for fact in offered):
            return "待人工确认", "semantics_unclear"
        comparators = {fact.get("comparator") for fact in offered}
        if rule.type == "duration" and comparators <= {"eq", "lt", "lte"}:
            if len(comparators) != 1:
                return "资料冲突", "conflicting_supplier_values"
            if comparators != {"eq"} and rule.operator not in {"lt", "lte"}:
                return "待人工确认", "semantics_unclear"
        elif comparators != {"eq"}:
            return "待人工确认", "semantics_unclear"
        if rule.type == "enum":
            passes = actual[0] in rule.values
        elif rule.type == "presence":
            # Source groups prove provenance, not independently verified material content.
            if rule_version in {"dynamic-rules-v12", "dynamic-rules-v13", "dynamic-rules-v14", "dynamic-rules-v15", "dynamic-rules-v16", "dynamic-rules-v17", "dynamic-rules-v18", "dynamic-rules-v19", "dynamic-rules-v20", "dynamic-rules-v21", "dynamic-rules-v22", "dynamic-rules-v23", "dynamic-rules-v24", "dynamic-rules-v25", "dynamic-rules-v26", "dynamic-rules-v27", "dynamic-rules-v28", "dynamic-rules-v29", "dynamic-rules-v30", "dynamic-rules-v31", "dynamic-rules-v32"} and actual[0] is True:
                return "待人工确认", "material_body_unverified"
            passes = actual[0] == rule.must_be_present
        elif rule.type == "duration" and comparators == {"lt"} and rule.operator == "lt":
            passes = actual[0] <= Decimal(rule.value)
        else:
            passes = _passes(rule, actual[0])
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return "待人工确认", "semantics_unclear"
    return ("满足", "threshold_met") if passes else ("不满足", "threshold_failed")


def evaluate_checklist(definition: ChecklistDefinition | dict, facts: list[dict],
                       coverage: dict[str, bool], *, snapshot_id: str, rule_version=RULE_VERSION,
                       item_coverage: dict[str, dict[str, bool]] | None = None,
                       item_bindings: dict | ReviewBindings | None = None) -> list[dict]:
    """Enumerate every enabled criterion and supplier after complete extraction."""
    assert_binding_rule(item_bindings, rule_version)
    definition = _definition(definition)
    if rule_version not in SUPPORTED_RULE_VERSIONS:
        raise ValueError("rule_version")
    if any(not isinstance(supplier, str) or type(complete) is not bool
           for supplier, complete in coverage.items()):
        raise ValueError("coverage_state")
    bound_identity = None
    if rule_version in BINDING_RULE_VERSIONS:
        bound_identity = binding_identity(item_bindings)
        binding_snapshot = (item_bindings.snapshot_id if isinstance(item_bindings, ReviewBindings)
                            else item_bindings["payload"].get("snapshot_id"))
        binding_checklist = (item_bindings.checklist_digest if isinstance(item_bindings, ReviewBindings)
                             else item_bindings["payload"].get("checklist_digest"))
        if binding_snapshot != snapshot_id or binding_checklist != digest(definition.model_dump(mode="json")):
            raise ValueError("item_binding_source_changed")
        enabled_items = {c.item_id for c in definition.criteria if c.enabled}
        if (not isinstance(item_coverage, dict) or set(item_coverage) != set(coverage)
                or any(not isinstance(v, dict) or set(v) != enabled_items
                       or any(type(done) is not bool for done in v.values())
                       or coverage[s] != (bool(v) and all(v.values())) for s, v in item_coverage.items())):
            raise ValueError("coverage_state")
    for fact in facts:
        if fact.get("snapshot_id") != snapshot_id:
            raise ValueError("fact_snapshot")
        _criterion(definition, fact.get("criterion_id"), fact.get("item_id"))
        if fact.get("supplier") not in coverage:
            raise ValueError("supplier_scope")
        if bound_identity and any(fact.get(k) != v for k, v in bound_identity.items()):
            raise ValueError("fact_integrity")
    items = {item.item_id: item for item in definition.items}
    results = []
    for supplier, complete in coverage.items():
        for criterion in definition.criteria:
            if not criterion.enabled:
                continue
            criterion_complete = (item_coverage[supplier][criterion.item_id]
                                  if bound_identity else complete)
            offered = [fact for fact in facts if fact["supplier"] == supplier
                       and fact["criterion_id"] == criterion.criterion_id]
            offered = sorted({fact["fact_id"]: fact for fact in offered}.values(), key=lambda fact: fact["fact_id"])
            refs = list(dict.fromkeys(ref for fact in offered for ref in fact_source_refs(fact)))
            status, reason = (_evaluate(criterion, items[criterion.item_id], offered, rule_version=rule_version)
                              if criterion_complete else (None, "coverage_incomplete"))
            if bound_identity and not criterion_complete and criterion.requires_manual_review:
                status, reason = "待人工确认", "requirement_manual"
            processing = "complete" if criterion_complete else "partial"
            result = {"snapshot_id": snapshot_id, "supplier": supplier,
                      "field_key": criterion.criterion_id, "criterion_id": criterion.criterion_id,
                      "item_id": criterion.item_id, "item_name": items[criterion.item_id].name,
                      "criterion_name": criterion.name,
                      "processing_status": processing, "business_status": status,
                      "reason_code": reason, "evidence_refs": refs, "reason_evidence_refs": refs,
                      "fact_ids": [fact["fact_id"] for fact in offered],
                      "rule_version": rule_version, "is_formal": criterion_complete}
            if bound_identity:
                result.update(bound_identity)
            material_groups = [{"fact_id": fact["fact_id"], "evidence_refs": source["evidence_refs"]}
                               for fact in offered for source in fact.get("material_sources", [])]
            if material_groups:
                result["material_source_groups"] = material_groups
            tax_groups = [{"fact_id": fact["fact_id"], "evidence_refs": source["evidence_refs"]}
                          for fact in offered for source in fact.get("tax_sources", [])]
            if tax_groups:
                result["tax_source_groups"] = tax_groups
            price_groups = [{"fact_id": fact["fact_id"], "evidence_refs": source["evidence_refs"]}
                            for fact in offered for source in fact.get("price_sources", [])]
            if price_groups:
                result["price_source_groups"] = price_groups
            identity = digest([definition.model_dump(mode="json"), offered, result])
            results.append({"check_result_id": identity, **result})
    return results
