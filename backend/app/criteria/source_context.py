"""Finite source relationships; original quotes stay original quotes."""

import re
from decimal import Decimal

from openpyxl.utils.cell import coordinate_to_tuple

from .validation import (
    COMPLEX,
    NUMBER_PATTERN,
    compact,
    count_metric_labels,
    mentions,
    metric_clause,
    number_pairs,
    source_span,
)

_HEADERS = {
    "供应商": "supplier", "品目": "sku", "型号": "sku", "SKU": "sku",
    "品目名称": "item", "数量": "quantity", "单位": "unit", "计量单位": "unit",
    "单价": "price", "说明": "note", "备注": "note",
}
_SKU_LABELS = {"采购型号", "供货型号", "型号", "SKU"}
_NON_COMMITMENT = re.compile(r"库存|样品|起订|历史|上次|上期|曾经|取消|旧报价|假设")
_ROW_SCOPE = re.compile(r"(?:以上|上述|本表)(?:的)?(?:数据|内容|参数|报价)")
_NAME_NEGATION = re.compile(r"^(?:未提供|不提供|不具备|没有|缺少|不采用|不使用|不含|不是|并非|非|无|不属于)")
_INDEPENDENT_COUNT_NOTE = re.compile(
    r"不含税|未含税|含税|税前|税后|税费另议|另有税务补充|"
    r"(?:发票|税务)说明(?:为|是|写)?(?:不含税|未含税|含税|税前|税后)")


def _independent_count_note(text):
    return all(_INDEPENDENT_COUNT_NOTE.fullmatch(part.strip())
               for part in re.split(r"[，,；;。]", text) if part.strip())


def table_headers(repo, entry):
    """Recognize one explicit first header row, never arbitrary source text."""
    selector = entry.payload()["selector"]
    if selector["kind"] != "xlsx" or selector["start_row"] <= 1:
        return []
    headers = [b for b in repo.blocks if b.document_id == entry.document_id
               and b.sheet == selector["sheet"] and b.cell and coordinate_to_tuple(b.cell)[0] == 1]
    labels = [compact(b.text) for b in headers]
    if (not headers or any(label not in _HEADERS for label in labels)
            or len(labels) != len(set(labels))
            or not any(_HEADERS[label] in {"supplier", "sku", "item"} for label in labels)):
        return []
    roles = [_HEADERS[label] for label in labels]
    if any(roles.count(role) > 1 for role in ("quantity", "unit", "sku", "item")):
        return []
    return sorted(headers, key=lambda b: coordinate_to_tuple(b.cell))


def supplier_footer_refs(repo, supplier, entries) -> set[str]:
    """Find the supplier identity at the end of a fully parsed multi-item quote sheet."""
    supplier_name = repo.supplier_name(supplier)
    if not supplier_name:
        return set()
    quote_ids = {d.document_id for d in repo.documents if d.supplier == supplier and d.role == "quote"
                 and d.parsed.status == "complete" and not d.parsed.coverage_issues}
    sheet_ranges = {}
    for entry in entries:
        selector = entry.payload()["selector"]
        if entry.document_id in quote_ids and selector["kind"] == "xlsx":
            sheet_ranges.setdefault((entry.document_id, selector["sheet"]), []).append(
                (entry.item_id, selector["end_row"]))

    refs = set()
    for (document_id, sheet), ranges in sheet_ranges.items():
        if len({item_id for item_id, _ in ranges}) < 2:
            continue
        cells = [(coordinate_to_tuple(b.cell), b) for b in repo.blocks
                 if b.document_id == document_id and b.sheet == sheet and b.cell]
        last_row = max((row for (row, _), _ in cells), default=0)
        if last_row <= max(end_row for _, end_row in ranges):
            continue
        last_cells = sorted(((col, block) for (row, col), block in cells if row == last_row),
                            key=lambda cell: cell[0])
        if len(last_cells) != 2:
            continue
        (label_col, label), (name_col, name) = last_cells
        if (name_col == label_col + 1 and label.text.strip() in {"供应商", "供应商:", "供应商："}
                and name.text.strip() == supplier_name):
            refs.update((label.evidence_id, name.evidence_id))
    return refs


def count_labels(criterion, item):
    labels = count_metric_labels(criterion, item)
    if criterion.rule.type == "numeric" and criterion.name.removeprefix(item.name).strip() == "交付数量":
        labels = ("数量", "采购数量", criterion.rule.unit + "数")
    return (*labels, "交付数量") if labels else ()


def count_value_blocks(repo, entry, selected, criterion, item):
    """Locate existing count/unit cells for a proposed one-time correction."""
    headers = table_headers(repo, entry) if count_labels(criterion, item) else []
    if not headers or any(not b.cell or b.sheet != headers[0].sheet for b in selected):
        return []
    if len({coordinate_to_tuple(b.cell)[0] for b in selected}) != 1:
        return []
    columns = {_HEADERS[compact(b.text)]: coordinate_to_tuple(b.cell)[1] for b in headers}
    if not {"quantity", "unit"} <= columns.keys():
        return []
    values = {coordinate_to_tuple(b.cell)[1]: b for b in selected}
    if not {columns["quantity"], columns["unit"]} <= values.keys():
        return []
    return sorted([values[columns[role]] for role in ("quantity", "unit")],
                  key=lambda b: coordinate_to_tuple(b.cell))


def _labelled_rows(repo, entry):
    headers = table_headers(repo, entry)
    if not headers:
        return
    roles = {_HEADERS[compact(b.text)]: coordinate_to_tuple(b.cell)[1] for b in headers}
    rows = {}
    for block in repo.read(list(entry.evidence_refs)):
        if block.cell and block.sheet == headers[0].sheet:
            row, column = coordinate_to_tuple(block.cell)
            rows.setdefault(row, {})[column] = block
    for columns in rows.values():
        yield headers, roles, columns


def table_price_source(repo, candidate, criterion, item, entry):
    """v22: a labelled bare price is known, its missing monetary bases are not."""
    if criterion.rule.type != "money" or not metric_labels(criterion, item):
        return None
    selected = repo.read(candidate.evidence_refs)
    for headers, roles, columns in _labelled_rows(repo, entry):
        price = columns.get(roles.get("price"))
        refs = {b.evidence_id for b in columns.values()}
        if (price is None or price.evidence_id not in candidate.evidence_refs
                or not set(candidate.evidence_refs) <= refs
                or not re.fullmatch(NUMBER_PATTERN, compact(price.text))):
            continue
        if candidate.unit:
            raise ValueError("fact_unit")
        selected = sorted(selected, key=lambda b: coordinate_to_tuple(b.cell))
        text = " ".join(b.text for b in selected)
        if compact(candidate.quote) != compact(text):
            raise ValueError("evidence_quote")
        row = sorted(columns.values(), key=lambda b: coordinate_to_tuple(b.cell))
        notes = [columns[coordinate_to_tuple(h.cell)[1]].text for h in headers
                 if _HEADERS[compact(h.text)] == "note" and coordinate_to_tuple(h.cell)[1] in columns]
        return {"blocks": selected, "text": text, "clause": "单价 " + price.text,
                "comparison": text, "enum_sku": False, "uncertain": True,
                "bare_price_value": price.text, "money_basis_text": " ".join([price.text, *notes]),
                "context_sources": [_context([b]) for b in [*headers, *row]]}
    return None


def _matching_count_rows(repo, entry, item, bound):
    if entry.identifier_class != "sku" or not entry.supplier_sku:
        return
    for other in bound.bindings.entries:
        if (other.supplier != entry.supplier or other.item_id != item.item_id
                or other.identifier_class != "sku" or other.supplier_sku != entry.supplier_sku):
            continue
        for headers, roles, columns in _labelled_rows(repo, other):
            required = {"quantity", "unit", "sku", "item"}
            if not required <= roles.keys() or not {roles[r] for r in required} <= columns.keys():
                continue
            quantity, unit = columns[roles["quantity"]], columns[roles["unit"]]
            if (compact(columns[roles["sku"]].text) != entry.supplier_sku
                    or compact(columns[roles["item"]].text) != item.name
                    or not re.fullmatch(NUMBER_PATTERN, compact(quantity.text))):
                continue
            yield headers, columns, quantity, unit


def source_repair_candidates(repo, candidate, criterion, item, entry, bound):
    """Suggestions from source fields only; the caller must validate each one."""
    cleared = candidate.model_copy(update={k: None for k in (
        "calendar", "start_event", "currency", "per_unit", "tax_basis")})
    if criterion.rule.type == "money":
        bare = cleared.model_copy(update={"unit": ""})
        projection = table_price_source(repo, bare, criterion, item, entry)
        yield (bare.model_copy(update={"value": compact(projection["bare_price_value"])})
               if projection else cleared)
    elif count_labels(criterion, item):
        rows = list(_matching_count_rows(repo, entry, item, bound))
        pairs = {(Decimal(q.text), compact(u.text)) for _, _, q, u in rows}
        if len(pairs) != 1:
            return
        text = " ".join(b.text for b in repo.read(candidate.evidence_refs))
        for _, _, quantity, unit in rows:
            value, source_unit = Decimal(quantity.text), compact(unit.text)
            if set(number_pairs(text, source_unit)) != {value}:
                continue
            clause = metric_clause(text, criterion.name) or metric_alias_clause(text, criterion, item)
            if clause is not None and re.search(NUMBER_PATTERN, clause) and set(number_pairs(clause, source_unit)) != {value}:
                continue
            yield cleared.model_copy(update={"value": compact(quantity.text), "unit": compact(unit.text)})


def corroborated_count_source(repo, candidate, criterion, item, entry, bound):
    """v22: matching structured quantity supports a manual, unproved relation."""
    if (not count_labels(criterion, item) or entry.identifier_class != "sku" or not entry.supplier_sku
            or not isinstance(candidate.value, str) or not re.fullmatch(NUMBER_PATTERN, candidate.value)):
        return None
    selected = repo.read(candidate.evidence_refs)
    if len(selected) != 1 or selected[0].cell or selected[0].page_idx is None:
        return None
    text = selected[0].text
    clauses = (metric_clause(text, criterion.name), metric_alias_clause(text, criterion, item))
    if any(clause is not None and Decimal(candidate.value) in number_pairs(clause, candidate.unit) for clause in clauses):
        return None
    if Decimal(candidate.value) not in number_pairs(text, candidate.unit):
        return None
    if compact(candidate.quote) != compact(text):
        raise ValueError("evidence_quote")
    for headers, columns, quantity, unit in _matching_count_rows(repo, entry, item, bound):
        if Decimal(quantity.text) == Decimal(candidate.value) and compact(unit.text) == candidate.unit:
            row = sorted(columns.values(), key=lambda b: coordinate_to_tuple(b.cell))
            identity = {*entry.anchor_refs, *((entry.payload().get("sku_anchor") or {}).get("evidence_refs", []))}
            return {"blocks": selected, "text": text, "clause": text, "comparison": text,
                    "enum_sku": False, "uncertain": True, "unresolved_identity": True,
                    "context_sources": [_context([b]) for b in [*headers, *row, *repo.read(sorted(identity))]]}
    return None


def confirmed_source_name(entry):
    """A confirmed name cannot turn a known negative declaration into a name."""
    name = entry.payload().get("source_name")
    return name if name and not (_NAME_NEGATION.search(name) or _NON_COMMITMENT.search(name)
                                or COMPLEX.search(name)) else None


def confirmed_name_count_source(repo, candidate, criterion, item, entry):
    """v23: the operator confirms identity; the full count grammar still applies."""
    name = confirmed_source_name(entry)
    if not name or not count_labels(criterion, item):
        return None
    selected = repo.read(candidate.evidence_refs)
    if len(selected) != 1 or name not in selected[0].text:
        return None
    text = selected[0].text
    if compact(candidate.quote) != compact(text):
        raise ValueError("evidence_quote")
    if (not isinstance(candidate.value, str) or not re.fullmatch(NUMBER_PATTERN, candidate.value)
            or Decimal(candidate.value) not in number_pairs(text, candidate.unit)):
        return None
    measurement = re.search(rf"{NUMBER_PATTERN}\s*{re.escape(candidate.unit)}", text)
    if measurement is None or name not in text[:measurement.start()]:
        return None
    identity = {*entry.anchor_refs, *entry.payload()["sku_anchor"]["evidence_refs"]}
    return {"blocks": selected, "text": text, "clause": text,
            "comparison": comparison_source(text, criterion, item), "enum_sku": False,
            "uncertain": bool(_NON_COMMITMENT.search(text)),
            "context_sources": [_context([b]) for b in repo.read(sorted(identity))]}


def _context(blocks):
    return {"evidence_refs": [b.evidence_id for b in blocks], "quote": " ".join(b.text for b in blocks)}


def _supplier_context(repo, bound, entry, item, name):
    """Supplier-name fields corroborating a complete product/SKU heading."""
    for other in bound.bindings.entries:
        if other.item_id != item.item_id or other.supplier != entry.supplier:
            continue
        headers = table_headers(repo, other)
        roles = {_HEADERS[compact(b.text)]: coordinate_to_tuple(b.cell)[1] for b in headers}
        if not {"supplier", "sku", "item"} <= roles.keys():
            continue
        rows = {}
        for block in repo.read(list(other.evidence_refs)):
            if block.cell:
                row, column = coordinate_to_tuple(block.cell)
                rows.setdefault(row, {})[column] = block
        for columns in rows.values():
            if (not {roles[role] for role in ("supplier", "sku", "item")} <= columns.keys()
                    or compact(columns[roles["sku"]].text) != entry.supplier_sku
                    or compact(columns[roles["item"]].text) != item.name):
                continue
            if compact(columns[roles["supplier"]].text) == name:
                return [_context([b]) for b in headers if _HEADERS[compact(b.text)] in {"supplier", "sku", "item"}] + [
                    _context([columns[roles[role]]]) for role in ("supplier", "sku", "item")]
    return []


def _affirmative_sku(text, item, sku, supplier_names):
    label = r"(?:型号|款号|SKU)\s*[:：]?\s*"
    product = rf"(?:品目\s*[:：]?\s*)?{re.escape(item.name)}"
    value = re.escape(sku)
    if re.fullmatch(rf"(?:{label})?{value}[。.]?", text, re.IGNORECASE):
        return True
    product_value = rf"{product}\s*[,，;；]?\s*(?:{label})?{value}[。.]?"
    if re.fullmatch(product_value, text, re.IGNORECASE):
        return True
    company, separator, declaration = text.partition("/")
    return bool(separator and compact(company) in supplier_names
                and re.fullmatch(product_value, declaration.strip(), re.IGNORECASE))


def projected_source(repo, candidate, criterion, item, entry, bound):
    """Prove only an explicit SKU declaration or labelled count/unit cells.

    The caller checks the complete primary reference set against one confirmed
    data range before calling this function. Headers never enlarge that range.
    """
    selected = repo.read(candidate.evidence_refs)
    label = criterion.name.removeprefix(item.name).strip()
    sku_refs = set((entry.payload().get("sku_anchor") or {}).get("evidence_refs", []))
    if (criterion.rule.type == "enum" and label in _SKU_LABELS and entry.identifier_class == "sku"
            and candidate.value == entry.supplier_sku and set(candidate.evidence_refs) == sku_refs):
        # The user-confirmed supplier declaration is read back from its original
        # source, independently of the buyer's allowed enum values.
        text = " ".join(b.text for b in selected)
        if compact(candidate.quote) != compact(text):
            raise ValueError("evidence_quote")
        names, sources = {entry.supplier}, []
        if "/" in text:
            company = compact(text.partition("/")[0])
            sources = _supplier_context(repo, bound, entry, item, company)
            if sources:
                names.add(company)
        return {"blocks": selected, "text": text, "clause": candidate.value, "comparison": text,
                "enum_sku": True, "context_sources": sources if "/" in text else [],
                "uncertain": not _affirmative_sku(text, item, entry.supplier_sku, names)}
    if not count_labels(criterion, item):
        return None
    headers = table_headers(repo, entry)
    if not headers or any(not b.cell or b.sheet != headers[0].sheet for b in selected):
        return None
    selected = sorted(selected, key=lambda b: coordinate_to_tuple(b.cell))
    rows = {coordinate_to_tuple(b.cell)[0] for b in selected}
    if len(rows) != 1:
        raise ValueError("evidence_relationship")
    row = rows.pop()
    row_blocks = sorted([b for b in repo.read(list(entry.evidence_refs)) if b.cell
                         and b.sheet == headers[0].sheet and coordinate_to_tuple(b.cell)[0] == row],
                        key=lambda b: coordinate_to_tuple(b.cell))
    by_column = {coordinate_to_tuple(b.cell)[1]: b for b in row_blocks}
    by_role = {_HEADERS[compact(b.text)]: b for b in headers if _HEADERS[compact(b.text)] != "note"}
    if not {"quantity", "unit"} <= by_role.keys():
        return None
    qh, uh = by_role["quantity"], by_role["unit"]
    value = by_column.get(coordinate_to_tuple(qh.cell)[1])
    unit = by_column.get(coordinate_to_tuple(uh.cell)[1])
    if value is None or unit is None or not re.fullmatch(NUMBER_PATTERN, compact(value.text)):
        return None
    identity_refs = {*entry.anchor_refs, *sku_refs}
    expected = {value.evidence_id, unit.evidence_id}
    if (not expected <= set(candidate.evidence_refs)
            or not set(candidate.evidence_refs) <= expected | identity_refs):
        return None
    if compact(candidate.unit) != compact(unit.text):
        raise ValueError("fact_unit")
    text = " ".join(b.text for b in selected)
    if compact(candidate.quote) != compact(text):
        raise ValueError("evidence_quote")
    context, uncertain = [], False
    for header in headers:
        role = _HEADERS[compact(header.text)]
        block = by_column.get(coordinate_to_tuple(header.cell)[1])
        if block is None:
            uncertain = uncertain or role in {"supplier", "sku", "item"}
            continue
        if role in {"quantity", "unit"}:
            continue
        context.append(_context([block]))
        value_text = compact(block.text)
        if role == "note":
            uncertain = uncertain or not _independent_count_note(value_text)
        elif role == "item":
            uncertain = uncertain or value_text != item.name
        elif role == "sku":
            uncertain = uncertain or value_text != entry.supplier_sku
        elif role == "price":
            uncertain = uncertain or re.fullmatch(NUMBER_PATTERN, value_text) is None
        elif role == "supplier":
            # This labelled field identifies the source's actor; a sentence or
            # parenthesized qualification is not a plain supplier-name value.
            uncertain = uncertain or re.fullmatch(r"[^()（）,，;；。:\s]+", value_text) is None
    clause = f"{qh.text} {value.text} {unit.text}"
    return {"blocks": selected, "text": text, "clause": clause, "comparison": clause,
            "enum_sku": False, "context_sources": [_context([qh, uh]), *context], "uncertain": uncertain}


def metric_labels(criterion, item):
    """Known metric families only; matching a label does not prove a value."""
    labels = count_labels(criterion, item)
    if criterion.rule.type == "duration":
        label = re.sub(r"^(?:工作日|自然日)", "", criterion.name.removeprefix(item.name).strip())
        labels = (label,) if label in {"交期", "交付期限", "交货期"} else ()
    if criterion.rule.type == "money":
        label = criterion.name.removeprefix(item.name).strip()
        labels = (("不含税单价", "未含税单价", "税前单价", "含税单价", "采购单价", "单价")
                  if label in {"不含税单价", "未含税单价", "税前单价", "含税单价", "采购单价", "单价",
                               "不含税单价上限", "未含税单价上限", "税前单价上限", "含税单价上限", "采购单价上限", "单价上限"} else ())
    return labels


def column_tables(repo, entry, definition, item):
    """Prove a complete known title row and one immediately adjacent data row."""
    if entry.identifier_class != "sku" or not entry.supplier_sku:
        return []
    names = {}
    for criterion in definition.criteria:
        if criterion.item_id == item.item_id:
            for name in metric_labels(criterion, item):
                names.setdefault(name, set()).add(criterion.criterion_id)
    rows = {}
    for block in repo.read(list(entry.evidence_refs)):
        if block.sheet and block.cell and block.text.strip():
            row, column = coordinate_to_tuple(block.cell)
            rows.setdefault((block.sheet, row), {})[column] = block
    tables = []
    for (sheet, row), columns in rows.items():
        headers = [columns[c] for c in sorted(columns)]
        roles = [names.get(compact(b.text).rstrip(":："), set()) for b in headers]
        if (len(headers) < 2 or any(len(role) != 1 for role in roles)
                or len({next(iter(role)) for role in roles}) != len(roles)
                or sorted(columns) != list(range(min(columns), max(columns) + 1))):
            continue
        values = rows.get((sheet, row + 1), {})
        if (set(values) != set(columns) or rows.get((sheet, row + 2))
                or any(other_sheet == sheet and other_row > row + 1 and set(other) == set(columns)
                       for (other_sheet, other_row), other in rows.items())):
            continue
        tables.append((headers, [values[c] for c in sorted(columns)]))
    return tables


def column_value_source(repo, candidate, criterion, item, entry, definition):
    """Keep the original primary span; prove its title with full row context."""
    selected = sorted(repo.read(candidate.evidence_refs), key=lambda b: coordinate_to_tuple(b.cell) if b.cell else (0, 0))
    for headers, values in column_tables(repo, entry, definition, item):
        for header, value in zip(headers, values, strict=True):
            if (compact(header.text).rstrip(":：") not in metric_labels(criterion, item)
                    or set(candidate.evidence_refs) not in ({value.evidence_id}, {header.evidence_id, value.evidence_id})):
                continue
            text = " ".join(b.text for b in selected)
            if compact(candidate.quote) != compact(text):
                raise ValueError("evidence_quote")
            clause = f"{header.text} {value.text}"
            return {"blocks": selected, "text": text, "clause": clause,
                    "comparison": comparison_source(clause, criterion, item), "money_basis_text": clause,
                    "context_sources": [_context(headers), _context(values)],
                    "uncertain": bool(_NON_COMMITMENT.search(clause) or COMPLEX.search(clause)
                                      or any(_ROW_SCOPE.search(b.text) for b in values))}
    return None


def labelled_value_source(repo, candidate, criterion, item, entry):
    """A single value may use its immediate, confirmed key in the same row."""
    selected, text = source_span(repo, candidate.evidence_refs, candidate.quote)
    if len(selected) != 1 or not selected[0].cell or compact(candidate.quote) != compact(text):
        return None
    value = selected[0]
    row, column = coordinate_to_tuple(value.cell)
    same_row = [b for b in repo.read(list(entry.evidence_refs)) if b.sheet == value.sheet and b.cell
                and coordinate_to_tuple(b.cell)[0] == row and b.text.strip()]
    if len(same_row) != 2:
        return None
    labels = [b for b in same_row if coordinate_to_tuple(b.cell)[1] == column - 1]
    if len(labels) != 1:
        return None
    label = labels[0]
    names = metric_labels(criterion, item)
    names = (*names, *(item.name + name for name in names),
             *((confirmed_source_name(entry) + name for name in names) if confirmed_source_name(entry) else ()))
    if compact(label.text).rstrip(":：") not in names:
        return None
    context = _context([label, value])
    _, combined = source_span(repo, context["evidence_refs"], context["quote"])
    return {"blocks": selected, "text": text, "clause": combined,
            "comparison": comparison_source(combined, criterion, item), "money_basis_text": combined,
            "context_sources": [context], "uncertain": bool(_NON_COMMITMENT.search(combined)
                or COMPLEX.search(combined))}


def packaging_reference_total(row):
    return (len(row) == 2 and compact(row[0].text) == "包装总价参考"
            and re.fullmatch(r"[0-9]+(?:[.][0-9]+)?元[。.]?", compact(row[1].text)) is not None)


def explicit_unquoted_source(repo, candidate, criterion, item, entry, *, allow_decline=False, batch_refs=None):
    """Only a complete current price field explicitly declining to quote is empty."""
    if criterion.rule.type != "money" or getattr(candidate, "material_sources", None):
        return None
    projected = labelled_value_source(repo, candidate, criterion, item, entry)
    blocks, text = source_span(repo, candidate.evidence_refs, candidate.quote)
    if compact(candidate.quote) != compact(text):
        return None
    context = projected["context_sources"][0] if projected else _context(blocks)
    if blocks[0].cell:
        row_number = coordinate_to_tuple(blocks[0].cell)[0]
        candidates = repo.blocks if batch_refs is not None else repo.read(list(entry.evidence_refs))
        same_row = {b.evidence_id for b in candidates if b.document_id == entry.document_id
                    and b.sheet == blocks[0].sheet and b.cell and coordinate_to_tuple(b.cell)[0] == row_number
                    and b.text.strip()}
        if same_row != set(context["evidence_refs"]):
            return None
    labels = metric_labels(criterion, item)
    if not labels:
        return None
    refusal = r"(?:未报价|不报价)" if allow_decline else "未报价"
    pattern = "(?:" + "|".join(map(re.escape, labels)) + rf")\s*[:：]?\s*(?:本次)?{refusal}[。.]?\s*"
    if re.fullmatch(pattern, context["quote"].strip()):
        if batch_refs is not None and not set(context["evidence_refs"]) <= batch_refs:
            return None
        return context["evidence_refs"]
    if batch_refs is None or not blocks[0].cell or not packaging_reference_total(blocks):
        return None

    # A reference total alone says nothing about the unit price. Require the separate
    # refusal field in the same binding, sheet and extraction batch.
    scoped_refs = set(entry.evidence_refs)
    sheet = [b for b in repo.blocks if b.document_id == entry.document_id
             and b.sheet == blocks[0].sheet and b.cell and b.text.strip()]
    price_labels = [b for b in sheet if b.evidence_id in scoped_refs and compact(b.text).rstrip(":：") in labels]
    if len(price_labels) != 1:
        return None
    price_row = coordinate_to_tuple(price_labels[0].cell)[0]
    total_row = coordinate_to_tuple(blocks[0].cell)[0]
    proof = [b for b in sheet if coordinate_to_tuple(b.cell)[0] in {price_row, total_row}]
    if len(proof) != 4 or not {b.evidence_id for b in proof} <= scoped_refs & batch_refs:
        return None
    field = sorted((b for b in proof if coordinate_to_tuple(b.cell)[0] == price_row),
                   key=lambda b: coordinate_to_tuple(b.cell)[1])
    if len(field) != 2 or field[0] != price_labels[0]:
        return None
    witness = _context(field)
    _, witness_text = source_span(repo, witness["evidence_refs"], witness["quote"])
    if re.fullmatch(pattern, witness_text.strip()):
        return [*candidate.evidence_refs, *witness["evidence_refs"]]
    return None


def metric_alias_clause(text, criterion, item):
    # A tax explanation can repeat the price label without being a second
    # price. Keep the whole source for numeric/basis and conflict validation.
    if criterion.rule.type == "money" and any(mentions(text, name) for name in metric_labels(criterion, item)):
        return text
    for name in sorted(metric_labels(criterion, item), key=len, reverse=True):
        clause = metric_clause(text, name)
        if clause is not None:
            return clause
    return None


def comparison_source(text, criterion, item):
    """Ignore only proved independent package mass or a bound item-name prefix."""
    if count_labels(criterion, item):
        unit = re.escape(criterion.rule.unit)
        match = re.fullmatch(rf"(.+?)[，,；;]\s*每{unit}\s*{NUMBER_PATTERN}\s*(?:千克|公斤|克|kg|g)[。.]?\s*", text)
        if match:
            return match[1]
    if criterion.rule.type == "duration":
        label = re.sub(r"^(?:工作日|自然日)", "", criterion.name.removeprefix(item.name).strip())
        if label in {"交期", "交付期限", "交货期"}:
            match = re.match(rf"([^:：，,；;。]*?){re.escape(label)}", text)
            if match and (not match[1] or item.name.endswith(match[1])):
                text = text[len(match[1]):]
            # Preserve the start and observed calendar, only normalize this
            # finite terminal delivery verb for the existing comparison grammar.
            text = re.sub(r"送达([。.]?\s*)$", r"交付\1", text)
    return text


def inline_tax_conflict(text, unit, item, *, source_name=None):
    """One explicit price plus unconditional contradictory invoice declarations."""
    if COMPLEX.search(text) or re.search(r"不是|不使用|不采用|未执行|历史|曾经|其他|另一个|如果|若", text):
        return False
    if source_name and _NON_COMMITMENT.search(text):
        return False
    tax = r"不含税|未含税|含税|税前|税后"
    price_label = r"不含税单价|未含税单价|税前单价|含税单价|采购单价|单价"
    price = rf"(?P<item>.*?)(?P<label>{price_label})\s*{NUMBER_PATTERN}\s*{re.escape(unit)}\s*(?P<tax>{tax})?"
    declaration = rf"(?:随附)?发票(?:说明)?(?:却)?(?:写|为|是)(?:本次)?(?:单价|价格)?(?P<tax>{tax})"
    bases, prices = set(), 0
    for part in re.split(r"[，,；;。]", text):
        part = part.strip()
        if not part:
            continue
        matched = re.fullmatch(price, part)
        if matched:
            prefix = matched["item"].strip()
            if prefix and prefix != source_name and (len(prefix) < 2 or not item.name.endswith(prefix)):
                return False
            prices += 1
            if matched["label"] in {"不含税单价", "未含税单价", "税前单价"}:
                bases.add("excluded")
            elif matched["label"] == "含税单价":
                bases.add("included")
        else:
            matched = re.fullmatch(rf"(?P<tax>{tax})", part) or re.fullmatch(declaration, part)
        if matched is None:
            return False
        if matched["tax"]:
            bases.add("excluded" if matched["tax"] in {"不含税", "未含税", "税前"} else "included")
    return prices == 1 and bases == {"included", "excluded"}
