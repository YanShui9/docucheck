import type { ChecklistDefinitionPayload, ChecklistView, ConversationRecord, DocumentRecord, DocumentsResult, StoredMessage } from '../api'
import { createdAt, documentEvidence, evidenceFor, initialChecklist, itemBindings, projects, quoteRows, reportRows, snapshot, tasks } from './fixtures'
import type { PreviewTask } from './fixtures'

interface PreviewRun {
  id: string
  conversationId: string
  messageId: string
  question: string
  scope: DocumentsResult
  checklist: ChecklistView | null
}

const checklists = new Map<string, ChecklistView>()
const originals = new Map<string, File>()
const runs = new Map<string, PreviewRun>()
const conversations = new Map<string, { record: ConversationRecord; messages: StoredMessage[] }>()
const id = () => crypto.randomUUID()
const reply = (value: unknown) => Response.json(value)
const rejected = (code: string, status = 404) => Response.json({ error: { code } }, { status })

function addRun(conversationId: string, question: string, scope: DocumentsResult, checklist: ChecklistView | null) {
  const run = { id: id(), conversationId, messageId: id(), question, scope, checklist }
  runs.set(run.id, run)
  return run
}

function addConversation(caseId: string) {
  const record = { id: id(), case_id: caseId, created_at: createdAt }
  const conversation = { record, messages: [] as StoredMessage[] }
  conversations.set(record.id, conversation)
  return conversation
}

function userMessage(content: string, run?: PreviewRun): StoredMessage {
  return { id: run?.messageId ?? id(), role: 'user', content, run_id: run?.id ?? null, created_at: createdAt }
}

function seedConversations() {
  for (const task of tasks) {
    const conversation = addConversation(task.record.id)
    const active = task.snapshots[0]!
    if (task.record.id === 'laptops') {
      const question = `${task.title}。比较各家的报价、交期和质保。`
      const run = addRun(conversation.record.id, question, active, initialChecklist(active, true))
      conversation.messages.push(userMessage(question, run))
      const earlier = task.snapshots[1]!
      addRun(conversation.record.id, '初次核验 · 两家供应商', earlier, initialChecklist(earlier, false))
    } else {
      conversation.messages.push(userMessage(task.title))
    }
  }
}

function currentChecklist(task: PreviewTask, data: DocumentsResult): ChecklistView {
  const current = task.snapshots[0] === data
  const saved = checklists.get(data.snapshot_id!)
  if (saved && current) return saved
  if (saved) return { ...saved, state: 'historical', is_current_snapshot: false, execution_available: false }
  return initialChecklist(data, current)
}

function changeChecklist(view: ChecklistView, action: string | undefined, init: RequestInit) {
  const body = JSON.parse(String(init.body)) as ChecklistDefinitionPayload & {
    criterion_ids: string[]; expected_revision: number; expected_checklist_revision: number; reason: string
  }
  if (!view.is_current_snapshot || body.expected_revision !== view.revision || body.expected_checklist_revision !== view.checklist_revision) {
    return rejected('revision_conflict', 409)
  }
  const revision = view.checklist_revision + 1
  const next = { ...view, checklist_revision: revision }
  if (init.method === 'PUT') {
    next.state = 'draft'
    next.draft = { items: body.items, criteria: body.criteria }
    next.execution_available = false
  } else if (action === 'confirm' && view.draft) {
    const criteria = view.draft.criteria.filter(item => body.criterion_ids.includes(item.criterion_id) && item.enabled)
    if (!criteria.length) return rejected('no_checklist_criteria', 422)
    next.state = 'confirmed'
    next.confirmed_version = { id: `checklist-${view.snapshot_id}-${revision}`, version: revision,
      snapshot_id: view.snapshot_id, revision: view.revision, confirmed_by: '林叙', reason: body.reason,
      definition: { items: view.draft.items, criteria }, manual_review_ids: [] }
    next.draft = null
    next.execution_available = true
  } else return rejected('preview_action_unavailable', 422)
  checklists.set(view.snapshot_id, next)
  return reply(next)
}

async function upload(task: PreviewTask, init: RequestInit) {
  const form = init.body
  if (!(form instanceof FormData)) return rejected('invalid_file', 422)
  const raw = form.get('file')
  const previous = task.snapshots[0]!
  if (!(raw instanceof File)) return rejected('invalid_file', 422)
  if (Number(form.get('expected_revision')) !== previous.revision) return rejected('revision_conflict', 409)
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', await raw.arrayBuffer()))
  if (task.snapshots[0] !== previous) return rejected('revision_conflict', 409)
  const material: DocumentRecord = {
    id: id(), original_name: raw.name, role: form.get('role') as DocumentRecord['role'],
    supplier_handle: form.get('supplier_handle')?.toString() ?? null, supplier_name: form.get('supplier_name')?.toString() ?? null,
    model_name: form.get('model_name')?.toString() ?? null, parse_status: 'pending',
    source_sha256: Array.from(hash, byte => byte.toString(16).padStart(2, '0')).join(''),
  }
  const documents = previous.documents.filter(item => item.id !== form.get('replace_document_id'))
  const previousChecklist = previous.snapshot_id ? currentChecklist(task, previous) : null
  task.record.revision += 1
  const version = snapshot(task.record.id, task.record.revision, [...documents, material])
  task.snapshots.unshift(version)
  originals.set(material.id, raw)
  const checklist = initialChecklist(version, true)
  checklists.set(checklist.snapshot_id, { ...checklist, state: previousChecklist ? 'needs_reconfirmation' : 'empty',
    execution_available: false, confirmed_version: null,
    previous_version_id: previousChecklist?.confirmed_version?.id ?? null })
  return reply({ document_id: material.id, revision: task.record.revision })
}

function makePdf(file: DocumentRecord) {
  const pages = new Map<number, string[]>()
  for (const row of documentEvidence(file)) {
    const index = row.page_idx ?? 0
    const lines = pages.get(index) ?? []
    lines.push(row.source_text.replace(/[\\()]/g, '\\$&'))
    pages.set(index, lines)
  }
  const pageRefs: string[] = []
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
  for (const lines of pages.values()) {
    const pageId = objects.length + 1
    pageRefs.push(`${pageId} 0 R`)
    const stream = ['0.11 0.27 0.58 rg 46 494 425 3 re f',
      'BT /F1 23 Tf 46 521 Td (DocuCheck - Procurement preview) Tj ET', '0.13 0.16 0.21 rg',
      ...lines.map((line, index) => `BT /F1 15 Tf 48 ${469 - index * 30} Td (${line}) Tj ET`)].join('\n')
    objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 520 600] /Resources << /Font << /F1 3 0 R >> >> /Contents ${pageId + 1} 0 R >>`,
      `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`)
  }
  objects[1] = `<< /Type /Pages /Kids [${pageRefs.join(' ')}] /Count ${pageRefs.length} >>`
  let pdf = '%PDF-1.4\n'
  const offsets = objects.map((value, index) => {
    const offset = pdf.length
    pdf += `${index + 1} 0 obj\n${value}\nendobj\n`
    return offset
  })
  return `${pdf}xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map(offset => `${String(offset).padStart(10, '0')} 00000 n \n`).join('')}trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${pdf.length}\n%%EOF\n`
}

async function original(file: DocumentRecord) {
  if (originals.has(file.id)) return new Response(originals.get(file.id))
  if (file.original_name.endsWith('.pdf')) return new Response(makePdf(file), { headers: { 'Content-Type': 'application/pdf' } })
  return spreadsheet('报价', [['核验条目', '原文报价'], ...quoteRows(file).map(row => [row.label, `${row.value} ${row.unit}`.trim()])])
}

async function spreadsheet(name: string, rows: string[][]) {
  const { utils, write } = await import('xlsx')
  const workbook = utils.book_new()
  utils.book_append_sheet(workbook, utils.aoa_to_sheet(rows), name)
  return new Response(write(workbook, { type: 'array', bookType: 'xlsx' }), {
    headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' },
  })
}

function sheetWindow(file: DocumentRecord, query: URLSearchParams) {
  const rows = quoteRows(file).map((row, index) => {
    const number = index + 2
    return { number, cells: [
      { address: `A${number}`, text: row.label, highlight: false },
      { address: `B${number}`, text: `${row.value} ${row.unit}`.trim(), highlight: query.get('cell') === `B${number}` },
    ] }
  })
  return reply({ sheet: query.get('sheet'), cell: query.get('cell'), rows })
}

function readCase(task: PreviewTask, segments: string[], query: URLSearchParams, init: RequestInit) {
  const [section, snapshotId, resource, itemId, action, detail] = segments
  const method = init.method ?? 'GET'
  const data = task.snapshots[0]!
  const caseId = task.record.id
  if (section === 'documents' && !snapshotId) {
    if (method === 'POST') return upload(task, init)
    if (method === 'GET') return reply(data)
  }
  if (section === 'conversations' && !snapshotId) {
    if (method === 'POST') return reply(addConversation(caseId).record)
    if (method !== 'GET') return rejected('preview_action_unavailable', 422)
    return reply({ conversations: [...conversations.values()].map(item => item.record).filter(item => item.case_id === caseId), next_offset: null })
  }
  if (section === 'runs' && !snapshotId && method === 'GET') return reply({ case_id: caseId, next_offset: null,
    runs: [...runs.values()].reverse().filter(run => run.scope.case_id === caseId && run.scope.snapshot_id === query.get('snapshot_id')).map(runSummary),
  })
  if (section === 'assessment') {
    if (snapshotId || method !== 'GET') return rejected('preview_action_unavailable', 422)
    const checklist = currentChecklist(task, data)
    return reply({ case_id: caseId, snapshot_id: data.snapshot_id, revision: data.revision, archived_at: task.record.archived_at ?? null,
      checklist_version_id: checklist.confirmed_version?.id ?? null, item_binding_version_id: null,
      suppliers: data.documents.filter(file => file.supplier_handle).map(file => ({ handle: file.supplier_handle, name: file.supplier_name })),
      criteria: checklist.confirmed_version?.definition.criteria ?? [], records: [],
    })
  }
  if (section !== 'snapshots') return rejected('preview_action_unavailable')
  if (!snapshotId) return reply({ case_id: caseId, next_before_revision: null,
    snapshots: task.snapshots.filter(item => item.snapshot_id).map(item => ({ id: item.snapshot_id, revision: item.revision, document_count: item.documents.length, created_at: createdAt })),
  })
  const version = task.snapshots.find(item => item.snapshot_id === snapshotId)
  if (!version) return rejected('not_found')
  if (resource === 'checklist') {
    const checklist = currentChecklist(task, version)
    if (!itemId && method === 'GET') return reply(checklist)
    if ((!itemId && method === 'PUT') || (itemId === 'confirm' && method === 'POST')) return changeChecklist(checklist, itemId, init)
    return rejected('preview_action_unavailable', 422)
  }
  if (method !== 'GET') return rejected('preview_action_unavailable', 422)
  if (resource === 'item-bindings') return reply(itemBindings(version, currentChecklist(task, version)))
  if (resource === 'evidence') {
    const found = version.documents.filter(file => !originals.has(file.id)).flatMap(documentEvidence).find(item => item.id === itemId)
    return found ? reply(found) : rejected('not_found')
  }
  if (resource === 'documents' && !itemId) return reply(version)
  const file = version.documents.find(item => item.id === itemId)
  if (!file) return rejected('not_found')
  if (action === 'original') {
    if (detail === 'sheet-window') return originals.has(file.id) ? rejected('not_found') : sheetWindow(file, query)
    return original(file)
  }
  if (action === 'evidence') {
    const after = Number(query.get('after_ordinal') ?? -1)
    const limit = Number(query.get('limit') ?? 100)
    const evidence = originals.has(file.id) ? [] : documentEvidence(file).filter(row => row.ordinal > after).slice(0, limit)
    return reply({ case_id: caseId, snapshot_id: snapshotId, document_id: file.id,
      parse_status: file.parse_status, parser_version: originals.has(file.id) ? null : 'preview',
      coverage_issues: [], evidence, next_ordinal: evidence.at(-1)?.ordinal ?? after })
  }
  return rejected('preview_action_unavailable')
}

function runSources(run: PreviewRun) {
  return run.scope.documents.filter(file => file.supplier_handle && !originals.has(file.id)).map(file => {
    const source = evidenceFor(file)
    return { evidence_id: source.id, document_name: file.original_name, source_text: source.source_text,
      page: source.page_idx === null ? null : source.page_idx + 1, sheet: source.sheet, cell: source.cell }
  })
}

function answerFor(run: PreviewRun) {
  const sources = runSources(run)
  const bullets = sources.map(source => `- ${source.document_name} · ${source.source_text}`).join('\n')
  const sourceLines = sources.map(source => `来源 [${source.evidence_id}]：${source.document_name} · ${source.page ? `第 ${source.page} 页` : `${source.sheet}!${source.cell}`}\n原文：${source.source_text}`)
  return `本次已确认并启用的指标审查完成；未确认或停用项未参与本次审查。\n\n已按资料版本 v${run.scope.revision} 核对 ${sources.length} 家供应商的报价、交期与质保。各项差异可在审查报告中逐项对照。\n\n${bullets}\n核验来源：\n${sourceLines.join('\n')}`
}

function runSummary(run: PreviewRun) {
  return { id: run.id, conversation_id: run.conversationId, snapshot_id: run.scope.snapshot_id,
    status: 'completed', revision: run.scope.revision, question: run.question, mode: 'standard',
    answer_text: run.checklist ? answerFor(run) : null, error_code: null, created_at: createdAt, updated_at: createdAt }
}

function readRun(run: PreviewRun, action: string | undefined, query: URLSearchParams) {
  const { scope, checklist } = run
  const task = tasks.find(item => item.record.id === scope.case_id)!
  const confirmed = checklist?.confirmed_version
  const version = currentChecklist(task, scope).confirmed_version
  const isCurrent = task.snapshots[0] === scope && (!checklist || confirmed?.id === version?.id)
  const identity = { run_id: run.id, case_id: scope.case_id, snapshot_id: scope.snapshot_id, revision: scope.revision,
    is_current: isCurrent, checklist_version_id: confirmed?.id, payload_digest: `preview-${run.id}` }
  switch (action) {
    case undefined: return reply({ ...runSummary(run), message_id: run.messageId,
      workflow: checklist ? 'review' : 'assistant', is_current: isCurrent, outcome_unknown: false, active_attempt_id: 'preview' })
    case 'assistant-result': return reply({ ...identity, checklist_revision: checklist?.checklist_revision ?? 0,
      result: { kind: 'chat', answer: '当前是工作台离线预览。可以浏览合成资料、审查要求与报告。', citations: [], candidate: null, changes: [] } })
    case 'events': return reply({ events: [{ seq: 1, kind: 'review', status: 'completed' }] })
    case 'context-usage': return reply({ ...identity, conversation_id: run.conversationId, attempt_id: 'preview', run_status: 'completed',
      record: { seq: 1, created_at: createdAt, phase: 'completed', status: 'completed', provider_called: false,
        estimate: { input_bytes: 7168, limit_bytes: 25600, model_window_tokens: 65536, output_reserved_tokens: 4096, safety_reserved_tokens: 2048 },
        usage: null, memory: null, summary_status: 'not_recorded' },
    })
    case 'checks': return confirmed ? reply({ ...identity, run_status: 'completed', checks: reportRows(scope, confirmed.definition).checks }) : rejected('not_found')
    case 'facts': return confirmed ? reply({ ...identity, available: true, fact_sets: reportRows(scope, confirmed.definition).factSets }) : rejected('not_found')
    case 'fact-corrections': return reply({ ...identity, corrections: [] })
    case 'progress': return reply({ ...identity, workflow: 'review', run_status: 'completed', validated_batches: 2, planned_batches: 2, coverage: {} })
    case 'export': {
      const checks = confirmed ? reportRows(scope, confirmed.definition).checks : []
      if (query.get('format') === 'xlsx') return spreadsheet('逐项核验', [
        ['品目', '指标', '供应商', '结论'],
        ...checks.map(check => [check.item_name, check.criterion_name, check.supplier, check.business_status ?? '处理未完成']),
      ])
      return reply({ result: { ...identity, checks }, sources: runSources(run) })
    }
    default: return rejected('preview_action_unavailable')
  }
}

function respond(url: URL, init: RequestInit) {
  const [resource, resourceId, ...path] = url.pathname.slice('/api/v1/'.length).split('/')
  if (resource === 'projects' && !resourceId) return init.method && init.method !== 'GET'
    ? rejected('preview_action_unavailable', 422) : reply({ projects })
  if (resource === 'projects' && path[0] === 'cases') return reply({ cases: tasks.map(task => task.record).filter(task => task.project_id === resourceId) })
  if (resource === 'cases' && !resourceId && init.method === 'POST') {
    const { project_id } = JSON.parse(String(init.body)) as { project_id: string }
    const record = { id: id(), project_id, revision: 0, created_at: new Date().toISOString() }
    tasks.unshift({ record, title: '', snapshots: [snapshot(record.id, 0, [])] })
    return reply(record)
  }
  if (resource === 'cases') {
    const task = tasks.find(item => item.record.id === resourceId)
    return task ? readCase(task, path, url.searchParams, init) : rejected('not_found')
  }
  if (resource === 'agent-runs') {
    if (init.method && init.method !== 'GET') return rejected('preview_action_unavailable', 422)
    const run = runs.get(resourceId ?? '')
    return run ? readRun(run, path[0], url.searchParams) : rejected('not_found')
  }
  if (resource === 'conversations' && path[0] === 'messages') {
    const conversation = conversations.get(resourceId ?? '')
    if (!conversation) return rejected('not_found')
    if (init.method === 'POST') {
      const task = tasks.find(item => item.record.id === conversation.record.case_id)!
      const body = JSON.parse(String(init.body)) as { content: string; operation: string; expected_revision: number;
        expected_checklist_version_id?: string; expected_item_binding_version_id?: string }
      const data = task.snapshots[0]!
      if (body.expected_revision !== data.revision) return rejected('revision_conflict', 409)
      const checklist = body.operation === 'review' ? currentChecklist(task, data) : null
      if (checklist && (!checklist.execution_available || data.documents.some(file => file.parse_status === 'pending') ||
        checklist.confirmed_version?.id !== body.expected_checklist_version_id ||
        itemBindings(data, checklist).current_version?.id !== body.expected_item_binding_version_id)) return rejected('review_context_changed', 409)
      const run = addRun(conversation.record.id, body.content, data, checklist)
      conversation.messages.push(userMessage(body.content, run))
      return reply({ message_id: run.messageId, run_id: run.id })
    }
    const offset = Number(url.searchParams.get('offset') ?? 0)
    const limit = Number(url.searchParams.get('limit') ?? 100)
    return reply({ conversation_id: resourceId, total: conversation.messages.length,
      messages: conversation.messages.slice(offset, offset + limit), next_offset: offset + limit < conversation.messages.length ? offset + limit : null })
  }
  if (resource === 'me' && resourceId === 'memories') return path.length || (init.method && init.method !== 'GET')
    ? rejected('preview_action_unavailable', 422) : reply({ revision: 0, records: [] })
  return rejected('preview_action_unavailable')
}

export function installPreviewApi() {
  seedConversations()
  const fetch = window.fetch.bind(window)
  window.fetch = async (input, init = {}) => {
    const url = new URL(input instanceof Request ? input.url : input, window.location.href)
    if (url.origin === window.location.origin && url.pathname.startsWith('/api/v1/')) return respond(url, init)
    return fetch(input, init)
  }
}
