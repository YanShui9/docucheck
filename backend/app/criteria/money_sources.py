"""Deterministic, independently located tax statements for bound money facts."""

import re
from decimal import Decimal

from openpyxl.utils.cell import coordinate_to_tuple

from ..evidence.repository import digest
from .item_bindings import (
    explicit_skus,
    identity_negated,
    pure_identity_block,
    unsupported_sku_declaration,
)
from .source_context import column_tables, packaging_reference_total
from .validation import (
    DURATION_START_EVENTS,
    NUMBER_PATTERN,
    compact,
    count_metric_labels,
    duration_measurements,
    duration_unit_calendar,
    mentions,
    money_basis,
    source_span,
    strict_source_comparator,
)

_TAX_LABEL = r"(?:税费口径|税口径|是否含税|税费说明|税说明|含税说明)"
# Collection is deliberately broader than interpretation: an unfamiliar tax
# qualification must remain visible and unresolved rather than disappear.
_TAX_MARKER = re.compile(r"税")
_BARE_TAX = re.compile(r"(?:价格|报价)?(?:均)?(?:不含税|未含税|含税|税前|税后)[。.]?")
_PRICE_LABEL = re.compile(r"单价|价格|报价|售价|金额|总价|总额|预算|参考价")
# v13 remains frozen for historical facts. Only an entire, recognized metadata
# row can be excluded in v14; extra text or amounts remain conservatively priced.
_QUOTE_METADATA = re.compile(
    r"报价(?:日期|时间)\s*[:：=]?\s*\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?"
    r"|报价有效期\s*[:：=]?\s*\d+(?:个)?(?:天|日|小时|月)"
    r"|报价编号\s*[:：=]?\s*[A-Za-z0-9_-]+"
)
_QUOTE_METADATA_LABEL = re.compile(r"报价(?:日期|时间|有效期|编号)[:：=]?")
_PDF_QUOTE_TITLE = re.compile(r"(?:(?:采购(?:与供货)?|供货|报价)资料|报价单)(?:（合成）|\(合成\))?")
_PDF_SUPPLIER_NAME = re.compile(r"[\w .&·-]+")
_PDF_SUPPLIER_TERMS = re.compile(r"运费|另收|另计|结算|生效|起订")
MAX_TAX_SOURCE_GROUPS = 64
MAX_PRICE_SOURCE_GROUPS = 64
# Positive, server-owned context grammar. Arbitrary buyer labels/values cannot
# establish that a row is independent of the price being checked.
_COUNT_UNITS = {"台", "箱", "件", "个", "部", "套", "只", "双", "批"}
_INDEPENDENT_NUMERIC = {
    "数量": _COUNT_UNITS, "采购数量": _COUNT_UNITS,
    "存储容量": {"GB", "TB", "MB"}, "内存容量": {"GB", "MB"}, "运行内存": {"GB", "MB"},
}
_BASIC_COLORS = {"黑色", "白色", "灰色", "红色", "蓝色", "绿色", "黄色", "银色", "棕色", "粉色", "紫色", "橙色"}
_INDEPENDENT_CONDITIONS = {"全新未激活", "全新未拆封", "全新", "未激活", "二手", "翻新", "已激活"}
_INDEPENDENT_MATERIALS = {"质保承诺书", "检测报告", "合格证", "认证证书", "产品说明书", "检验报告"}
_UNIT_PRICE_LABEL = r"(?:不含税单价|未含税单价|税前单价|含税单价|采购单价|单价)"
_CURRENCY = r"(?:人民币|CNY|RMB|元|￥|¥|美元|USD|US\$|欧元|EUR|€)"
_UNIT_PRICE = re.compile(
    rf"\s*(?P<label>{_UNIT_PRICE_LABEL})(?:\s*(?P=label))?\s*[:：=]?\s*"
    rf"(?:(?P<before>{_CURRENCY})\s*)?(?P<amount>\d{{1,12}}(?:\.\d{{1,6}})?)\s*"
    rf"(?:(?P<after>{_CURRENCY})\s*)?"
    r"[/／]\s*(?P<unit>把|台|箱|件|个|部|套|只|双|批|公斤|千克|kg|吨|米|平方米)\s*"
    r"(?:[（(]?(?:含税|不含税|未含税|税前|税后)[）)]?)?[。.]?\s*", re.IGNORECASE)


def _source_text(repo, row, column_refs=()):
    text = " ".join(block.text for block in row)
    if tuple(block.evidence_id for block in row) not in column_refs:
        source_span(repo, [block.evidence_id for block in row], text)
    return text


def _price_signature(repo, row, basic_attributes=False, source_fields=False, column_refs=()):
    """Interpret a whole simple price span, without buyer defaults or model help."""
    if len(row) > 4:
        return None
    try:
        text = _source_text(repo, row, column_refs)
    except ValueError:
        return None
    if source_fields:
        text = re.sub(r"[,，]\s*(?=(?:含税|不含税|未含税|税前|税后)[。.]?\s*$)", " ", text)
    matched = _UNIT_PRICE.fullmatch(text)
    if not matched or (matched["unit"] == "把" and not basic_attributes):
        return None
    # Currency is derived from the same complete tokens accepted by the grammar.
    currency, _, _ = money_basis(" ".join(filter(None, (matched["before"], matched["after"]))), "")
    _, _, tax = money_basis(text, "")
    if currency is None or tax == "unspecified":
        return None
    return Decimal(matched["amount"]), currency, matched["unit"], tax


def _independent_metric(text, definition, item, basic_attributes=False, count_aliases=False, source_fields=False):
    """Recognize a whole other metric; arbitrary notes never inherit its label."""
    if _PRICE_LABEL.search(text):
        return None
    for criterion in definition.criteria:
        if criterion.item_id != item.item_id or criterion.rule.type == "money":
            continue
        rule = criterion.rule
        count_labels = count_metric_labels(criterion, item) if count_aliases else ()
        label = re.escape(criterion.name)
        if count_labels:
            label = "(?:" + "|".join(map(re.escape, (criterion.name, *count_labels))) + ")"
        heading = rf"{label}(?:\s*{label})?\s*[:：]?\s*"
        if not re.match(heading, text):
            continue
        if rule.type in {"numeric", "duration"}:
            units = _INDEPENDENT_NUMERIC.get(criterion.name, set())
            if count_labels:
                units = _COUNT_UNITS
            if basic_attributes and (criterion.name in {"数量", "采购数量"} or count_labels):
                units = units | {"把"}
            if rule.type == "numeric" and rule.unit not in units:
                continue
            if rule.type == "duration" and (criterion.name not in {"交付期限", "交货期限", "交货期"}
                                            or not source_fields and rule.start_event not in DURATION_START_EVENTS):
                continue
            if source_fields:
                units = (units if rule.type == "numeric" else
                         [unit for _, unit in duration_measurements(text) if duration_unit_calendar(unit)])
            else:
                units = ([rule.unit] if rule.type == "numeric" else
                         {"natural_days": ["自然日", "天", "日"], "working_days": ["工作日"],
                          "months": ["月"]}[rule.calendar])
            if any(strict_source_comparator(text, criterion, item, unit,
                       start_event=getattr(rule, "start_event", None), bound_aliases=True,
                       count_aliases=count_aliases) != "unknown"
                   for unit in units):
                return criterion.criterion_id
        elif rule.type == "enum":
            values = (_INDEPENDENT_CONDITIONS if criterion.name == "商品状态" else
                      _BASIC_COLORS if basic_attributes and criterion.name == "颜色" else set())
            if values and re.fullmatch(heading + r"(?:" + "|".join(map(re.escape, values)) + r")[。.]?", text):
                return criterion.criterion_id
        elif rule.type == "presence":
            if criterion.name in _INDEPENDENT_MATERIALS and re.fullmatch(
                    heading + r"(?:已附|已提供|提供)\s*(?:本采购品目对应的)?" + label + r"[。.]?", text):
                return criterion.criterion_id
    return None


def _plain_pdf_quote_field(repo, row, entry, item):
    """Recognize standalone document metadata in a confirmed single-page quote."""
    if len(row) != 1:
        return False
    block = row[0]
    if (block.role != "quote" or block.page_idx != 0 or block.bbox is None
            or entry.payload()["selector"]["kind"] != "whole"):
        return False
    if not any(doc.document_id == block.document_id and doc.parsed.total_pages == 1
               and doc.parsed.status == "complete" and not doc.parsed.coverage_issues for doc in repo.documents):
        return False
    text = block.text.strip()
    supplier_name = repo.supplier_name(entry.supplier)
    if (supplier_name and _PDF_SUPPLIER_NAME.fullmatch(supplier_name) and not _PDF_SUPPLIER_TERMS.search(supplier_name)
            and re.fullmatch(r"供应商\s*[:：]\s*" + re.escape(supplier_name), text)):
        return True
    if block.ordinal != 0 or not _PDF_QUOTE_TITLE.fullmatch(text):
        return False
    anchors = repo.read(list(entry.anchor_refs))
    if len(anchors) != 1:
        return False
    anchor = anchors[0]
    return (anchor.document_id == block.document_id and anchor.page_idx == 0 and anchor.ordinal == 1
            and anchor.bbox is not None and block.bbox[3] < anchor.bbox[1]
            and pure_identity_block(anchor.text, item.name, entry.supplier_sku))


def _safe_price_context(repo, row, entry, definition, item, basic_attributes=False, count_aliases=False,
                        source_fields=False, column_refs=(), *, pdf_quote_fields=False):
    text = " ".join(block.text for block in row).strip()
    if not text:
        return True
    try:
        _source_text(repo, row, column_refs)
    except ValueError:
        return False
    if pdf_quote_fields and _plain_pdf_quote_field(repo, row, entry, item):
        return True
    supplier_identity = (source_fields and len(row) == 2 and compact(row[0].text).rstrip(":：") == "供应商"
                         and row[1].text.strip() == repo.supplier_name(entry.supplier))
    return (supplier_identity or _price_signature(repo, row, basic_attributes, source_fields, column_refs) is not None or _is_quote_metadata(row)
            or pure_identity_block(text, item.name, entry.supplier_sku)
            or _tax_basis(text) != "unspecified"
            or _independent_metric(text, definition, item, basic_attributes, count_aliases, source_fields) is not None)


def _multiple_price_scope(repo, price_rows, scoped_rows, entry, main_refs, definition, item, basic_attributes=False,
                          count_aliases=False, source_fields=False, column_refs=(), *, price_conflicts=False):
    """Separate equivalent prices from distinct amounts with proved common terms."""
    if len(price_rows) < 2 or not any(
            price_entry == entry and main_refs <= {b.evidence_id for b in row}
            for price_entry, row in price_rows):
        return None
    signatures = [_price_signature(repo, row, basic_attributes, source_fields, column_refs) for _, row in price_rows]
    if None in signatures:
        return None
    equivalent = len(set(signatures)) == 1
    if not equivalent and (
            not price_conflicts or len(price_rows) != 2 or len({signature[1:] for signature in signatures}) != 1
            or len({price_entry.document_id for price_entry, _ in price_rows}) != 2
            or any(price_entry.identifier_class != "sku" or not price_entry.supplier_sku
                   or price_entry.payload()["selector"]["kind"] != "whole"
                   or any(block.role != "quote" or not block.sheet or not block.cell
                          or re.search(r"已作废|已失效|已撤回|历史报价|参考报价", block.sheet) for block in row)
                   or tuple(block.evidence_id for block in row) in column_refs for price_entry, row in price_rows)
            or any(compact(row[0].text).startswith("报价有效期") for _, row in scoped_rows)):
        return None
    if any(not _safe_price_context(repo, row, source_entry, definition, item, basic_attributes, count_aliases, source_fields, column_refs)
           for source_entry, row in scoped_rows):
        return None
    if not equivalent:
        declared_terms = {}
        for source_entry, row in scoped_rows:
            text = " ".join(block.text for block in row)
            metric = _independent_metric(text, definition, item, basic_attributes, count_aliases, source_fields)
            if metric is not None:
                by_document = declared_terms.setdefault(metric, {})
                by_document.setdefault(source_entry.document_id, set()).add(re.sub(r"\s+", "", text))
        if any(len({frozenset(terms) for terms in by_document.values()}) > 1 for by_document in declared_terms.values()):
            return None
    for price_entry, _ in price_rows:
        if (price_entry.identifier_class not in {"category", "sku"}
                or price_entry.supplier_sku != entry.supplier_sku):
            return None
        text = "\n".join(b.text for source_entry, row in scoped_rows if source_entry == price_entry for b in row)
        if (identity_negated(text, item.name) or unsupported_sku_declaration(text)
                or re.search(r"另一型号|其他型号|不属于本次", text)
                or any(other.item_id != item.item_id and mentions(text, other.name) for other in definition.items)):
            return None
        skus = explicit_skus(text)
        expected = {price_entry.supplier_sku.casefold()} if price_entry.supplier_sku else set()
        if skus and skus != expected:
            return None
    return "resolved" if equivalent else "conflict"


def _rows(blocks):
    rows = {}
    for block in blocks:
        key = ((block.document_id, block.sheet, coordinate_to_tuple(block.cell)[0])
               if block.sheet and block.cell else (block.document_id, block.evidence_id))
        rows.setdefault(key, []).append(block)
    for row in rows.values():
        if all(block.sheet and block.cell for block in row):
            row.sort(key=lambda block: coordinate_to_tuple(block.cell))
        yield row


def _tax_basis(text):
    text = re.sub(r"\s+", "", text)
    matched = re.fullmatch(rf"{_TAX_LABEL}[:：=]?(?:为|是)?(不含税|未含税|含税|税前|税后)[。.]?", text)
    if matched:
        return "included" if matched[1] in {"含税", "税后"} else "excluded"
    yes_no = re.fullmatch(r"是否含税[:：=]?(是|否)[。.]?", text)
    if yes_no:
        return "included" if yes_no[1] == "是" else "excluded"
    if _BARE_TAX.fullmatch(text):
        return "excluded" if re.search(r"不含税|未含税|税前", text) else "included"
    return "unspecified"


def _is_quote_metadata(row):
    # Keep cell and word boundaries: deleting whitespace could absorb an extra
    # amount such as "Q20261019 30 CNY" into an otherwise valid identifier.
    parts = [block.text.strip() for block in row if block.text.strip()]
    if len(parts) == 2 and _QUOTE_METADATA_LABEL.fullmatch(parts[0]):
        return bool(_QUOTE_METADATA.fullmatch(parts[0].rstrip(":：=") + ":" + parts[1]))
    return len(parts) == 1 and bool(_QUOTE_METADATA.fullmatch(parts[0]))


def _independent_packaging_refs(repo, blocks, entry, *, labelled_price):
    """Verify intact packing and reference-total rows beside an unconditional per-piece price."""
    if labelled_price and len(blocks) == 1 and blocks[0].cell:
        value = blocks[0]
        row_number = coordinate_to_tuple(value.cell)[0]
        row = sorted((b for b in repo.blocks if b.document_id == entry.document_id and b.sheet == value.sheet
                      and b.cell and b.text.strip() and coordinate_to_tuple(b.cell)[0] == row_number),
                     key=lambda b: coordinate_to_tuple(b.cell)[1])
        if len(row) != 2 or row[1] != value or row[0].evidence_id not in entry.evidence_refs:
            return set()
        blocks = row
    if len(blocks) != 2 or not all(b.cell and b.role == "quote" for b in blocks):
        return set()
    signature = _price_signature(repo, blocks, source_fields=True)
    if signature is None or signature[2] != "个":
        return set()
    scoped = set(entry.evidence_refs)
    sheet = [b for b in repo.blocks if b.document_id == entry.document_id and b.cell
             and b.sheet == blocks[0].sheet and b.text.strip()]
    totals, packing = [], []
    for row in _rows(sheet):
        refs = {b.evidence_id for b in row}
        if len(row) != 2 or not refs <= scoped:
            continue
        if coordinate_to_tuple(row[1].cell)[1] != coordinate_to_tuple(row[0].cell)[1] + 1:
            continue
        if packaging_reference_total(row):
            totals.append(refs)
        elif compact(row[0].text) == "装箱方式" and re.fullmatch(r"每箱[1-9][0-9]*个[。.]?", compact(row[1].text)):
            packing.append(refs)
    if len(totals) == len(packing) == 1:
        return totals[0] | packing[0]
    return set()


def money_tax_sources(repo, bound, entry, blocks, definition, item, main_tax, *, quote_metadata=False,
                      consistent_prices=False, basic_attributes=False, check_price_context=False, count_aliases=False,
                      source_fields=False, column_headers=False, price_conflicts=False, pdf_quote_fields=False,
                      packaging_rows=False, labelled_packaging_price=False):
    """Scan all confirmed ranges for this supplier/item, never model-selected rows.

    Only a complete, contiguous Excel row in the same confirmed range as the
    supplier/item's unique price can establish applicability. v15 also recognizes
    complete equivalent prices carrying their own tax basis. Other independently
    bound prices and tax sources remain visible for a human to resolve.
    """
    main_refs = {block.evidence_id for block in blocks}
    main_text = re.sub(r"\s+", "", " ".join(block.text for block in blocks))
    main_tax_conflicted = (bool(re.search(r"不含税|未含税|税前|excluded", main_text, re.IGNORECASE))
                           and bool(re.search(r"(?<!不)(?<!未)含税|税后|included", main_text, re.IGNORECASE)))
    scoped_rows, column_refs = [], set()
    for source_entry in bound.bindings.entries:
        if source_entry.item_id != item.item_id or source_entry.supplier != entry.supplier:
            continue
        source_blocks = repo.read(list(source_entry.evidence_refs))
        if check_price_context:
            source_blocks.sort(key=lambda block: block.ordinal)
        if any(block.document_id != source_entry.document_id or block.source_hash != source_entry.source_sha256
               or block.parser_version != source_entry.parser_version for block in source_blocks):
            raise ValueError("item_binding_source_changed")
        if any(block.role not in {"quote", "spec"} or block.supplier != entry.supplier for block in source_blocks):
            raise ValueError("supplier_scope")
        pairs = [list(pair) for headers, values in (column_tables(repo, source_entry, definition, item) if column_headers else [])
                 for pair in zip(headers, values, strict=True)]
        column_refs.update(tuple(b.evidence_id for b in pair) for pair in pairs)
        projected = {b.evidence_id for pair in pairs for b in pair}
        scoped_rows.extend((source_entry, row) for row in _rows([b for b in source_blocks if b.evidence_id not in projected]))
        scoped_rows.extend((source_entry, pair) for pair in pairs)
    if packaging_rows and (independent := _independent_packaging_refs(repo, blocks, entry, labelled_price=labelled_packaging_price)):
        scoped_rows = [(e, row) for e, row in scoped_rows
                       if e != entry or not {b.evidence_id for b in row} <= independent]
    main_rows = [row for source_entry, row in scoped_rows if source_entry == entry]
    price_rows = []
    for source_entry, row in scoped_rows:
        text = " ".join(block.text for block in row)
        if _PRICE_LABEL.search(text) and re.search(NUMBER_PATTERN, text):
            if quote_metadata and _is_quote_metadata(row):
                continue
            price_rows.append((source_entry, row))
    unique_price = (len(price_rows) == 1
                    and price_rows[0][0] == entry
                    and main_refs <= {block.evidence_id for block in price_rows[0][1]}
                    and len(re.findall(NUMBER_PATTERN, " ".join(b.text for b in price_rows[0][1]))) == 1)
    multiple_price_scope = (consistent_prices and _multiple_price_scope(
        repo, price_rows, scoped_rows, entry, main_refs, definition, item, basic_attributes, count_aliases, source_fields,
        column_refs, price_conflicts=price_conflicts))
    equivalent_prices = multiple_price_scope == "resolved"
    context_clear = True
    source_rows = list(price_rows)
    if check_price_context:
        for source_entry, row in scoped_rows:
            # The main price span has already passed the fact/source validator.
            if unique_price and source_entry == entry and main_refs == {b.evidence_id for b in row}:
                continue
            if not _safe_price_context(repo, row, source_entry, definition, item, basic_attributes, count_aliases,
                                       source_fields, column_refs,
                                       pdf_quote_fields=pdf_quote_fields and unique_price and source_entry == entry):
                context_clear = False
                if (source_entry, row) not in source_rows:
                    source_rows.append((source_entry, row))
                break  # Cite one blocking statement; do not claim all unknown notes are listed.
    price_sources = []
    for price_entry, row in source_rows:
        refs = [block.evidence_id for block in row]
        if set(refs) <= main_refs or (not check_price_context and (unique_price or equivalent_prices)
                                     and main_refs <= set(refs)):
            continue
        text = " ".join(block.text for block in row)
        contiguous = len(row) <= 4
        if contiguous:
            try:
                source_span(repo, refs, text)
            except ValueError:
                contiguous = False
        for group in [row] if contiguous else [[block] for block in row]:
            if len(price_sources) >= MAX_PRICE_SOURCE_GROUPS:
                raise ValueError("money_price_source_budget")
            group_refs = [block.evidence_id for block in group]
            group_quote = " ".join(block.text for block in group)
            source_span(repo, group_refs, group_quote)
            price_sources.append({"evidence_refs": group_refs, "quote": compact(group_quote),
                                  "item_binding_entry_digest": digest(price_entry.payload())})
    all_main_text = "\n".join(block.text for row in main_rows for block in row)
    mixed_items = any(other.item_id != item.item_id and mentions(all_main_text, other.name)
                      for other in definition.items)
    same_sheet = (all(block.sheet and block.cell for block in blocks)
                  and len({block.sheet for block in blocks}) == 1)
    sources, seen = [], set()
    for source_entry, row in scoped_rows:
        text = " ".join(block.text for block in row)
        normalized = re.sub(r"\s+", "", text)
        if not (_TAX_MARKER.search(normalized) or _BARE_TAX.fullmatch(normalized)):
            continue
        refs = [block.evidence_id for block in row]
        if set(refs) <= main_refs:
            continue
        if tuple(refs) in seen:
            continue
        seen.add(tuple(refs))
        # A broken/oversized row is not silently omitted or joined. Preserve
        # each original block and keep the whole statement unresolved.
        contiguous = len(row) <= 4
        if contiguous:
            try:
                source_span(repo, refs, text)
            except ValueError:
                contiguous = False
        groups = [row] if contiguous else [[block] for block in row]
        basis = _tax_basis(text)
        resolved = (contiguous and basis != "unspecified" and unique_price and same_sheet
                    and not mixed_items and entry.identifier_class in {"category", "sku"}
                    and source_entry == entry and row[0].sheet == blocks[0].sheet
                    and all(block.sheet and block.cell for block in row))
        # A comparable complete price carries its own explicit tax basis.
        # This never assigns a separate note to another document's price.
        signature = (_price_signature(repo, row, basic_attributes, source_fields, column_refs)
                     if multiple_price_scope or (source_fields and unique_price and source_entry == entry
                                              and main_refs <= set(refs)) else None)
        if signature is not None:
            resolved = True
            basis = signature[3]
        for group in groups:
            if len(sources) >= MAX_TAX_SOURCE_GROUPS:
                raise ValueError("money_tax_source_budget")
            group_refs = [block.evidence_id for block in group]
            group_quote = " ".join(block.text for block in group)
            source_span(repo, group_refs, group_quote)
            sources.append({"evidence_refs": group_refs, "quote": compact(group_quote),
                            "tax_basis": basis if contiguous or tuple(refs) in column_refs else "unspecified",
                            "scope_state": "resolved" if resolved else "unclear",
                            "item_binding_entry_digest": digest(source_entry.payload())})
    unclear = main_tax_conflicted or any(source["scope_state"] != "resolved" for source in sources)
    bases = {source["tax_basis"] for source in sources if source["scope_state"] == "resolved"}
    if main_tax != "unspecified":
        bases.add(main_tax)
    conflict = len(bases) > 1
    effective = next(iter(bases)) if len(bases) == 1 and not unclear else main_tax
    price_scope = "resolved" if context_clear and (unique_price or equivalent_prices) else "unclear"
    if context_clear and multiple_price_scope == "conflict" and not unclear and not conflict:
        price_scope = "conflict"
    return {"tax_sources": sources, "tax_scope_state": "unclear" if unclear else "resolved",
            "tax_conflict": conflict, "effective_tax_basis": effective,
            "price_sources": price_sources, "price_scope_state": price_scope}
