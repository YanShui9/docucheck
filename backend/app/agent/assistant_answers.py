"""Display model summaries beside verified citations; never make formal findings."""

import re
from decimal import Decimal
from typing import Literal

from openpyxl.utils.cell import coordinate_to_tuple
from pydantic import Field

from ..criteria.models import Contract, Criterion, Number, ProcurementItem
from ..criteria.validation import (
    NUMBER_PATTERN,
    money_basis,
    number_pairs,
    source_span,
    strict_source_comparator,
)
from ..evidence.repository import digest

NO_EVIDENCE_ANSWER = "本次检索未找到可直接回答问题的原文。"


class EvidenceAnswer(Contract):
    version: Literal[1]
    text: str = Field(min_length=1, max_length=1200, pattern=r"\S")


class BudgetComparison(Contract):
    """A scenario estimate; prices must come from the answer's checked citations."""

    quantity: Number = Field(description="本次采购数量的数值；数量单位从引用单价原文推导。")
    budget: Number = Field(description="本次总预算，固定以人民币元计；例如5万元填写50000。")
    prices: list[list[str]] = Field(min_length=1, max_length=6,
                                  description="每家一组evidence_id，同时引用单价字段名、数值和税费说明；例如同一行的A3含税单价与B3数值，不能只引数值。")


def _quote_basis(text):
    text = re.sub(r"\s+", "", text)
    return money_basis(text, re.sub(r"不含税|未含税|含税|税前|税后|[()（）]", " ", text))


def _complete_price_source(selected, repo):
    refs = {c["evidence_id"] for c in selected}
    text = re.sub(r"\s+", "", " ".join(c["quote"] for c in selected))
    if (re.search(r"不含税|未含税|税前", text)
            and re.search(r"(?<!不)(?<!未)含税|税后", text)):
        return False
    for c in selected:
        if repo.read([c["evidence_id"]])[0].text != c["quote"]:
            return False
        if c.get("cell"):
            row = coordinate_to_tuple(c["cell"])[0]
            if any(b.evidence_id not in refs for b in repo.blocks if b.document_id == c["document_id"]
                   and b.sheet == c["sheet"] and b.cell and coordinate_to_tuple(b.cell)[0] == row):
                return False
    return True


def compare_budget(comparison: BudgetComparison, question: str, citations: list[dict], repo) -> str:
    by_id = {c["evidence_id"]: c for c in citations}
    first_refs = comparison.prices[0]
    if not first_refs or any(ref not in by_id for ref in first_refs):
        raise ValueError("quote_calculation_source")
    first_text = " ".join(by_id[ref]["quote"] for ref in first_refs)
    quantity_unit = _quote_basis(first_text)[1]
    if not quantity_unit:
        raise ValueError("quote_calculation_source")
    quantity, budget = Decimal(comparison.quantity), Decimal(comparison.budget)
    buyer = "\n".join(c["quote"] for c in citations if c["role"] == "requirement")
    quantities = number_pairs(question, quantity_unit) or number_pairs(buyer, quantity_unit)
    def budgets(text):
        return [Decimal(n) * (10000 if wan else 1) for n, wan in re.findall(
            rf"预算\s*(?:仍为|仍是|为|是|[:：])?\s*({NUMBER_PATTERN})\s*(万?)\s*元(?!\s*[/／])", text)]
    if quantity <= 0 or budget <= 0 or set(quantities) != {quantity} or set(budgets(question) or budgets(buyer)) != {budget}:
        raise ValueError("quote_calculation_input")
    # Reuse formal measurement grammar, without creating a saved requirement.
    item = ProcurementItem(item_id="estimate", name="报价")
    criterion = Criterion(criterion_id="estimate", item_id=item.item_id, name="单价",
        rule={"type": "money", "operator": "eq", "value": "0", "currency": "CNY",
              "per_unit": quantity_unit, "tax_basis": "unspecified"},
        source={"kind": "user_defined", "reason": "仅用于肯定等值报价的形式校验"})
    lines = [f"按测算数量{quantity:f}{quantity_unit}、预算{budget:f}元："]
    for refs in comparison.prices:
        if not refs or any(ref not in by_id for ref in refs):
            raise ValueError("quote_calculation_source")
        selected = [by_id[ref] for ref in refs]
        selected.sort(key=lambda c: coordinate_to_tuple(c["cell"] or "A1"))
        refs = [c["evidence_id"] for c in selected]
        text = " ".join(c["quote"] for c in selected)
        try:
            source_span(repo, refs, text)
        except ValueError as exc:
            raise ValueError("quote_calculation_source") from exc
        currency, per_unit, tax = _quote_basis(text)
        values = number_pairs(re.sub(r"\s*[/／]\s*", "/", text), "元/" + quantity_unit)
        price_text = re.sub(r"[,，;；]?\s*税费(?:另议|待确认)", "", text)
        if (not _complete_price_source(selected, repo) or "单价" not in text or any(c["role"] != "quote" for c in selected) or currency != "CNY"
                or per_unit != quantity_unit or len(values) != 1 or values[0] < 0
                or strict_source_comparator(price_text, criterion, item, "元/" + quantity_unit, bound_aliases=True) != "eq"):
            raise ValueError("quote_calculation_source")
        total = quantity * values[0]
        difference = total - budget
        gap = f"高于预算{difference:f}元" if difference > 0 else f"低于预算{-difference:f}元" if difference < 0 else "等于预算"
        basis = "含税" if tax == "included" else "最终含税总额待确认"
        sources = "".join(f"[{ref}]" for ref in refs)
        lines.append(f"- {selected[0]['supplier']}：{quantity:f}×{values[0]:f}={total:f}元，数值{gap}；{basis}。{sources}")
    return "\n".join(lines)


def prepare_answer(text: str, citations: list[dict]) -> EvidenceAnswer:
    if not citations:
        return EvidenceAnswer(version=1, text=NO_EVIDENCE_ANSWER)
    text = text.strip()
    for index, citation in enumerate(citations, 1):
        ref = citation["evidence_id"]
        text = text.replace(f"[{ref}]", f"[{index}]").replace(ref, f"[{index}]")
    if re.search(r"[a-fA-F0-9]{64}", text):
        raise ValueError("evidence_answer_reference")
    return EvidenceAnswer(version=1, text=text)


def validate_answer_numbers(text: str, citations: list[dict]) -> None:
    """Reject invented numeric values before appending program-calculated text.

    This is a bounded value guard, not a claim of general semantic entailment.
    Persisted legacy answers retain their original protocol.
    """
    if not citations:
        return

    def values(value):
        value = re.sub(r"\[[a-fA-F0-9]{64}\]|\[\d+\]", "", value)
        return {Decimal(n.replace(",", "")) * {"万": 10000, "亿": 100000000, "": 1}[scale]
                for n, scale in re.findall(r"(-?\d+(?:,\d{3})*(?:\.\d+)?)\s*(万|亿)?", value)}

    if not values(text) <= values("\n".join(c["quote"] for c in citations)):
        raise ValueError("evidence_answer_value")


def grounded_answer(citations: list[dict], repo, retrieval: dict | None) -> str:
    """Publish source text, or a narrowly verified price, never free model prose."""
    if not citations:
        return NO_EVIDENCE_ANSWER
    groups = {}
    for index, c in enumerate(citations, 1):
        row = coordinate_to_tuple(c["cell"])[0] if c.get("cell") else c["evidence_id"]
        groups.setdefault((c["document_id"], c.get("sheet"), row), []).append((index, c))
    lines = []
    for group in groups.values():
        group.sort(key=lambda pair: coordinate_to_tuple(pair[1]["cell"] or "A1"))
        selected = [c for _, c in group]
        refs = [c["evidence_id"] for c in selected]
        text = " ".join(c["quote"] for c in selected)
        marks = "".join(f"[{index}]" for index, _ in group)
        first = selected[0]
        identity = "买方要求" if first["role"] == "requirement" else f"供应商 {first['supplier']} 的资料"
        try:
            source_span(repo, refs, text)
            complete = _complete_price_source(selected, repo)
            currency, unit, tax = _quote_basis(text)
            values = number_pairs(re.sub(r"\s*[/／]\s*", "/", text), "元/" + (unit or ""))
            item = ProcurementItem(item_id="quote", name="报价")
            criterion = Criterion(criterion_id="quote", item_id=item.item_id, name="单价",
                rule={"type": "money", "operator": "eq", "value": "0", "currency": "CNY",
                      "per_unit": unit or "待核对", "tax_basis": "unspecified"},
                source={"kind": "user_defined", "reason": "只核对原文简单单价，不生成审查结论"})
            simple = (complete and retrieval and retrieval.get("item_id") and retrieval.get("item_binding_version_id")
                      and retrieval.get("item_binding_digest") and all(c["role"] == "quote" for c in selected)
                      and "单价" in text and currency == "CNY" and unit and len(values) == 1 and values[0] >= 0
                      and strict_source_comparator(text, criterion, item, "元/" + unit,
                                                   bound_aliases=True, money_aliases_v13=True) == "eq")
        except ValueError:
            simple = False
        if simple:
            basis = {"included": "含税", "excluded": "不含税，最终含税金额待确认"}.get(tax, "税口径未说明，最终含税金额待确认")
            lines.append(f"{identity}：单价{values[0]:f}元/{unit}，{basis}。{marks}")
        else:
            # Separate cells when no source relationship is proven; do not
            # invent a row/header relationship just to make a shorter answer.
            for index, c in group:
                scope = "买方要求" if c["role"] == "requirement" else f"供应商 {c['supplier']} 的资料"
                line = f"{scope} · {c['location']}，原文：{c['quote']} [{index}]"
                if len(line) > 350:
                    line = f"{scope} · {c['location']}：原文较长，请打开完整引用核对限定条件。[{index}]"
                lines.append(line)
    notice = "仅依据本次已读原文；复杂口径或品目归属仍需核对。需要完整审查时，请使用“正式核验”入口。"
    chosen = []
    for line in lines:
        if sum(map(len, chosen)) + len(line) > 1000:
            chosen.append("另有引用未在正文展开，请一并查看完整原文；暂不据此作完整判断。")
            break
        chosen.append(line)
    return "\n".join([*chosen, notice])


def answer_digest(payload: dict) -> str | None:
    if payload.get("evidence_answer") is None:
        return None
    return digest({key: payload[key] for key in ("evidence_answer", "citations", "retrieval")})


def render_answer(answer: dict | EvidenceAnswer, citations: list[dict], retrieval: dict | None = None) -> str:
    parsed = EvidenceAnswer.model_validate(answer)
    # Reapply display/no-evidence guards when loading persisted results too.
    if prepare_answer(parsed.text, citations) != parsed:
        raise ValueError("evidence_answer_changed")
    text = parsed.text
    if retrieval and retrieval.get("degraded_reason"):
        notices = {
            "item_binding_not_confirmed": "请先确认资料与品目的对应；本次没有扩大到其他品目的资料。",
            "vector_item_scope_unrepresentable": "本次在已确认资料范围内使用关键词检索。",
            "vector_item_scope_budget": "本次在已确认资料范围内使用关键词检索。",
        }
        text += "\n" + notices.get(retrieval["degraded_reason"], "本次使用关键词检索，语义检索暂不可用。")
    return text
