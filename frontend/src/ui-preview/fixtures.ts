import type {
  CaseRecord, ChecklistCriterion, ChecklistDefinitionPayload, ChecklistView, DocumentRecord, DocumentsResult,
  DynamicCheckResult, DynamicFactSet, EvidenceRecord, Project,
} from '../api'
import type { ItemBindingView } from '../itemBindings'

export const createdAt = '2026-11-24T08:42:00Z'
export const projects: Project[] = [
  { id: 'office', name: '年度办公硬件采购', role: 'owner', created_at: createdAt },
  { id: 'network', name: '机房与网络设备采购', role: 'viewer', created_at: createdAt },
]

export const vendors = [
  { handle: 'morning', name: '晨星科技', amount: '6950', delivery: '10', warranty: '3', monitor: '2480', charge: '90' },
  { handle: 'vista', name: '远景信息', amount: '7590', delivery: '20', warranty: '3', monitor: '2520', charge: '65' },
  { handle: 'signal', name: '华信数科', amount: '6560', delivery: '12', warranty: '1', monitor: '2400', charge: '90' },
]

const requirement: DocumentRecord = {
  id: 'requirement', original_name: 'Q4 办公硬件采购需求单.pdf', role: 'requirement',
  supplier_handle: null, supplier_name: null, model_name: null, parse_status: 'complete', source_sha256: '0'.repeat(64),
}
const supplierDocuments: DocumentRecord[] = vendors.map((vendor, index) => ({
  id: vendor.handle, original_name: `${vendor.name}_${index === 2 ? '报价与质保说明.pdf' : 'Q4 硬件报价.xlsx'}`,
  role: 'quote', supplier_handle: vendor.handle, supplier_name: vendor.name,
  model_name: '办公硬件 Q4', parse_status: 'complete', source_sha256: `${index + 1}`.repeat(64),
}))

export function snapshot(caseId: string, revision: number, documents: DocumentRecord[]): DocumentsResult {
  return { case_id: caseId, revision, snapshot_id: revision ? `snapshot-${caseId}-${revision}` : null, documents }
}
export interface PreviewTask { record: CaseRecord; title: string; snapshots: DocumentsResult[] }
export const tasks: PreviewTask[] = [
  { record: { id: 'laptops', project_id: 'office', revision: 3, created_at: createdAt },
    title: 'Q4 研发办公笔记本与显示器比选',
    snapshots: [snapshot('laptops', 3, [requirement, ...supplierDocuments]), snapshot('laptops', 2, [requirement, ...supplierDocuments.slice(0, 2)])] },
  { record: { id: 'meeting', project_id: 'office', revision: 1, created_at: '2026-11-18T08:00:00Z' },
    title: '总部会议室音视频终端更新',
    snapshots: [snapshot('meeting', 1, [{ ...requirement, original_name: '会议室设备需求单.pdf' }])] },
  { record: { id: 'archived', project_id: 'office', revision: 1, created_at: '2026-11-15T08:00:00Z', archived_at: createdAt },
    title: '办公打印机采购', snapshots: [snapshot('archived', 1, [requirement])] },
  { record: { id: 'switch', project_id: 'network', revision: 1, created_at: '2026-11-12T08:00:00Z' },
    title: '核心交换机扩容比价', snapshots: [snapshot('switch', 1, [requirement])] },
]

const rules: Pick<ChecklistCriterion, 'criterion_id' | 'item_id' | 'name' | 'rule'>[] = [
  { criterion_id: 'price', item_id: 'laptop', name: '含税单价上限', rule: { type: 'money', operator: 'lte', value: '7200', unit: '元/台', currency: 'CNY', tax_basis: 'included', per_unit: '台' } },
  { criterion_id: 'delivery', item_id: 'laptop', name: '全部到货周期', rule: { type: 'duration', operator: 'lte', value: '15', unit: '日', calendar: 'natural_days', start_event: '合同签订' } },
  { criterion_id: 'warranty', item_id: 'laptop', name: '原厂上门质保', rule: { type: 'numeric', operator: 'gte', value: '3', unit: '年' } },
  { criterion_id: 'monitor-price', item_id: 'monitor', name: '含税单价上限', rule: { type: 'money', operator: 'lte', value: '2600', unit: '元/台', currency: 'CNY', tax_basis: 'included', per_unit: '台' } },
  { criterion_id: 'charge', item_id: 'monitor', name: 'Type-C 反向供电', rule: { type: 'numeric', operator: 'gte', value: '90', unit: 'W' } },
  { criterion_id: 'resolution', item_id: 'monitor', name: '分辨率', rule: { type: 'enum', operator: 'in', values: ['3840×2160'] } },
]
const definition: ChecklistDefinitionPayload = {
  items: [{ item_id: 'laptop', name: '研发办公笔记本电脑', specification: '40 台' },
    { item_id: 'monitor', name: '27 英寸 4K 显示器', specification: '40 台' }],
  criteria: rules.map(entry => ({ ...entry, required: true, enabled: true, conditions: [],
    source: { kind: 'user_defined', reason: '离线预览采购要求' } })),
}

export function initialChecklist(data: DocumentsResult, isCurrent: boolean): ChecklistView {
  const snapshotId = data.snapshot_id!
  const items = data.case_id === 'meeting' ? [{ item_id: 'meeting', name: '会议室音视频终端' }] : definition.items
  const criteria = data.case_id === 'meeting' ? [{ ...definition.criteria[0]!, item_id: 'meeting' }] : definition.criteria
  return { case_id: data.case_id, snapshot_id: snapshotId, revision: data.revision, is_current_snapshot: isCurrent,
    checklist_revision: 1, state: isCurrent ? 'confirmed' : 'historical', draft: null, previous_version_id: null,
    execution_available: isCurrent, issues: [],
    confirmed_version: { id: `checklist-${snapshotId}-1`, version: 1, snapshot_id: snapshotId, revision: data.revision,
      definition: { items, criteria }, confirmed_by: '林叙', reason: '初次确认', manual_review_ids: [] },
  }
}

export function quoteRows(file: DocumentRecord) {
  const vendor = vendors.find(item => item.handle === file.supplier_handle)
  return vendor ? [
    { id: 'price', label: '笔记本含税单价', pdfLabel: 'Laptop quote', value: vendor.amount, unit: '元/台', pdfUnit: 'CNY per unit' },
    { id: 'delivery', label: '到货周期', pdfLabel: 'Delivery after signing', value: vendor.delivery, unit: '日', pdfUnit: 'calendar days' },
    { id: 'warranty', label: '原厂质保', pdfLabel: 'On-site warranty', value: vendor.warranty, unit: '年', pdfUnit: vendor.warranty === '1' ? 'year' : 'years' },
    { id: 'monitor-price', label: '显示器含税单价', pdfLabel: 'Display quote', value: vendor.monitor, unit: '元/台', pdfUnit: 'CNY per unit' },
    { id: 'charge', label: 'Type-C 供电', pdfLabel: 'Type-C charging', value: vendor.charge, unit: 'W', pdfUnit: 'W' },
    { id: 'resolution', label: '分辨率', pdfLabel: 'Resolution', value: '3840×2160', unit: '', pdfUnit: '' },
  ] : []
}

export function evidenceFor(file: DocumentRecord, row = 0): EvidenceRecord {
  const quote = quoteRows(file)[row]
  const pdf = file.original_name.endsWith('.pdf')
  const source = !quote ? 'Procurement limit: 7200 CNY per laptop.'
    : pdf ? `${quote.pdfLabel}: ${quote.value.replace('×', ' x ')} ${quote.pdfUnit}`.trim()
      : `${quote.label} ${quote.value} ${quote.unit}`.trim()
  return { id: file.source_sha256.slice(0, 63) + row.toString(16), document_id: file.id, ordinal: row,
    source_text: source,
    page_idx: pdf ? Math.floor(row / 3) : null, bbox: pdf ? [.09, .195 + row % 3 * .05, .9, .239 + row % 3 * .05] : null,
    page_width_pt: pdf ? 520 : null, page_height_pt: pdf ? 600 : null,
    sheet: pdf ? null : '报价', cell: pdf ? null : `B${row + 2}`, parser_version: 'preview' }
}
export function documentEvidence(file: DocumentRecord): EvidenceRecord[] {
  return Array.from({ length: Math.max(1, quoteRows(file).length) }, (_, index) => evidenceFor(file, index))
}

export function itemBindings(data: DocumentsResult, checklist: ChecklistView): ItemBindingView {
  const snapshotId = data.snapshot_id!
  const checklistVersion = checklist.confirmed_version
  const entries = data.documents.filter(file => vendors.some(vendor => vendor.handle === file.id)).flatMap(file => {
    return (checklistVersion?.definition.items ?? []).filter(item => ['laptop', 'monitor'].includes(item.item_id)).map(item => {
      const group = item.item_id === 'laptop' ? 0 : 1
      const source = evidenceFor(file, group * 3)
      return {
        document_id: file.id, source_sha256: file.source_sha256, parser_version: 'preview', item_id: item.item_id,
        selector: source.page_idx !== null ? { kind: 'pdf' as const, start_page: group + 1, end_page: group + 1 }
          : { kind: 'xlsx' as const, sheet: '报价', start_row: 2 + group * 3, end_row: 4 + group * 3, start_column: 1, end_column: 2 },
        anchor: { evidence_refs: [source.id], quote: source.source_text },
        identifier_class: 'category' as const, supplier_sku: null, sku_anchor: null, single_item_confirmed: false,
        supplier: file.supplier_handle!, evidence_refs: [source.id], source_fingerprint: file.source_sha256,
        anchor_fingerprint: source.id, source_name: file.original_name,
      }
    })
  })
  const version = entries.length && checklistVersion ? {
    id: `bindings-${checklistVersion.id}`, version: 1, snapshot_id: snapshotId, checklist_version_id: checklistVersion.id,
    digest: 'preview-bindings', confirmed_by: '林叙', reason: '按报价文件确认范围', confirmed_at: createdAt,
    payload: { schema_version: 1 as const, case_id: data.case_id, snapshot_id: snapshotId, checklist_version_id: checklistVersion.id,
      checklist_digest: 'preview-checklist', entries },
  } : null
  return { case_id: data.case_id, snapshot_id: snapshotId, binding_revision: version ? 1 : 0,
    current_version: version, historical_version: null, state: version ? 'confirmed' : 'empty' }
}

export function reportRows(data: DocumentsResult, requirements: ChecklistDefinitionPayload) {
  const checks: DynamicCheckResult[] = []
  const factSets: DynamicFactSet[] = []
  for (const criterion of requirements.criteria) {
    const seed = rules.find(rule => rule.criterion_id === criterion.criterion_id)
    const knownRule = seed?.item_id === criterion.item_id && !criterion.conditions.length &&
      JSON.stringify(seed.rule) === JSON.stringify(criterion.rule)
    for (const vendor of vendors) {
      const document = data.documents.find(file => file.id === vendor.handle)
      if (!document) continue
      const quotes = quoteRows(document)
      const index = quotes.findIndex(quote => quote.id === criterion.criterion_id)
      const source = index === -1 ? null : evidenceFor(document, index)
      const value = quotes[index]?.value ?? ''
      const unit = criterion.rule.unit ?? ''
      const fact = `${vendor.handle}-${criterion.criterion_id}`
      const needsConfirmation = !source || !knownRule || (vendor.handle === 'signal' && criterion.criterion_id === 'resolution')
      const pass = criterion.rule.operator === 'lte' ? Number(value) <= Number(criterion.rule.value)
        : criterion.rule.operator === 'gte' ? Number(value) >= Number(criterion.rule.value)
        : criterion.rule.values?.includes(value) ?? false
      checks.push({ supplier: vendor.handle, item_id: criterion.item_id,
        item_name: requirements.items.find(item => item.item_id === criterion.item_id)?.name ?? '',
        criterion_id: criterion.criterion_id, criterion_name: criterion.name, field_key: criterion.criterion_id,
        processing_status: 'complete', business_status: needsConfirmation ? '待人工确认' : pass ? '满足' : '不满足',
        reason_code: needsConfirmation ? 'semantics_unclear' : pass ? 'threshold_met' : 'threshold_failed',
        is_formal: !needsConfirmation, evidence_refs: source ? [source.id] : [], reason_evidence_refs: [],
        fact_ids: needsConfirmation ? [] : [fact], rule_version: 'preview',
      })
      if (needsConfirmation || !source) continue
      factSets.push({ fact_set_id: `facts-${fact}`, supplier: vendor.handle, field_key: criterion.criterion_id,
        criterion_id: criterion.criterion_id, rule: criterion.rule, facts: [{
          fact_id: fact, item_id: criterion.item_id, criterion_id: criterion.criterion_id, supplier: vendor.handle,
          raw_value: value, raw_unit: unit, value, unit, evidence_refs: [source.id], quote: source.source_text,
          role: 'quote', currency: criterion.rule.currency, per_unit: criterion.rule.per_unit,
          tax_basis: criterion.rule.tax_basis, calendar: criterion.rule.calendar, start_event: criterion.rule.start_event,
        }],
      })
    }
  }
  return { checks, factSets }
}
