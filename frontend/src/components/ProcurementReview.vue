<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { accessToken } from '../auth'
import { apiRequest } from '../api'
import type { ChecklistCriterion, DocumentsResult, EvidenceRecord } from '../api'
import { ruleSummary } from '../ruleSummary'

interface DocumentEvidenceResult { case_id: string; snapshot_id: string; document_id: string; evidence: EvidenceRecord[]; next_ordinal: number }
interface AssessmentRecord {
  id: string; kind: 'criterion' | 'supplier' | 'task'; supplier: string; criterion_id: string | null; criterion_name: string | null
  outcome: string; reason: string; is_current: boolean; is_latest: boolean; created_at: string; actor: string
  calculated_status: string | null
  evidence: { id: string; quote: string; original_name: string; sheet: string | null; cell: string | null; page_idx: number | null }[]
}
interface AssessmentView {
  case_id: string; revision: number; snapshot_id: string | null; archived_at: string | null
  checklist_version_id: string | null
  item_binding_version_id: string | null
  suppliers: { handle: string; name: string }[]; criteria: ChecklistCriterion[]; records: AssessmentRecord[]
}
const props = defineProps<{ caseId: string; revision: number; documents: DocumentsResult | null; canWrite: boolean; open?: boolean; refreshKey?: number }>()
const emit = defineEmits<{ openEvidence: [target: { caseId: string; snapshotId: string; evidenceId: string }] }>()
const opened = ref(false)
const data = ref<AssessmentView | null>(null)
const loading = ref(false), saving = ref(false), error = ref('')
const kind = ref<'criterion' | 'supplier'>('criterion'), supplier = ref(''), criterionId = ref('')
const outcome = ref('needs_information'), reason = ref(''), documentId = ref('')
const evidence = ref<EvidenceRecord[]>([]), refs = ref<string[]>([]), nextOrdinal = ref(-1), hasMore = ref(false)
const enterFact = ref(false), factValue = ref(''), factUnit = ref('')
let generation = 0, sourceGeneration = 0, requestKey: string | null = null
const names: Record<string, string> = { satisfied: '人工认为符合', not_satisfied: '人工认为不符', needs_information: '待澄清或补充', continue: '继续评审', pending: '待澄清或补充', rejected: '本次不采用', archived: '完成并归档', reopened: '重新开启' }
const selectedCriterion = computed(() => data.value?.criteria.find(c => c.criterion_id === criterionId.value))
const files = computed(() => (props.documents?.documents ?? []).filter(d => d.supplier_handle === supplier.value))
const writable = computed(() => props.canWrite && data.value && !data.value.archived_at && data.value.revision === props.revision)
const vendorName = (id: string) => data.value?.suppliers.find(s => s.handle === id)?.name ?? id
function clearSources() { sourceGeneration++; documentId.value = ''; evidence.value = []; refs.value = []; hasMore.value = false }
watch([supplier, kind], () => { clearSources(); outcome.value = kind.value === 'supplier' ? 'pending' : 'needs_information'; enterFact.value = false })
watch(criterionId, () => { enterFact.value = false; factValue.value = ''; factUnit.value = '' })
watch([kind, supplier, criterionId, outcome, reason, enterFact, factValue, factUnit, () => refs.value.join(',')], () => { requestKey = null })
async function load() {
  const ticket = ++generation, id = props.caseId
  loading.value = true; error.value = ''
  try {
    const view = await apiRequest<AssessmentView>(`/cases/${id}/assessment`, accessToken)
    if (ticket !== generation) return
    if (view.case_id !== id || view.revision !== props.revision) throw new Error('revision_conflict')
    data.value = view
    if (!view.suppliers.some(s => s.handle === supplier.value)) supplier.value = view.suppliers[0]?.handle ?? ''
    if (!view.criteria.some(c => c.criterion_id === criterionId.value)) criterionId.value = view.criteria[0]?.criterion_id ?? ''
  } catch { if (ticket === generation) error.value = '暂时无法读取处理记录，请刷新任务后重试。' }
  finally { if (ticket === generation) loading.value = false }
}
function toggle(event: Event) { opened.value = (event.target as HTMLDetailsElement).open; if (opened.value) void load() }
watch(() => [props.caseId, props.revision, props.refreshKey, props.canWrite], () => {
  generation++; clearSources(); data.value = null; reason.value = ''; requestKey = null
  if (opened.value || props.open) void load()
})
watch(() => props.open, value => { if (value) { opened.value = true; void load() } }, { immediate: true })
async function sources(more = false) {
  const snapshot = data.value?.snapshot_id, id = documentId.value, ticket = ++sourceGeneration
  if (!more) { evidence.value = []; refs.value = []; nextOrdinal.value = -1 }
  if (!id || !snapshot) return
  try {
    const view = await apiRequest<DocumentEvidenceResult>(`/cases/${props.caseId}/snapshots/${snapshot}/documents/${id}/evidence?after_ordinal=${more ? nextOrdinal.value : -1}&limit=50`, accessToken)
    if (ticket !== sourceGeneration) return
    if (view.case_id !== props.caseId || view.snapshot_id !== snapshot || view.document_id !== id) throw new Error('source_changed')
    evidence.value = more ? [...evidence.value, ...view.evidence] : view.evidence
    nextOrdinal.value = view.next_ordinal; hasMore.value = view.evidence.length === 50
  } catch { if (ticket === sourceGeneration) error.value = '暂时无法读取原文，请重试。' }
}
async function save() {
  if (!writable.value || saving.value || !reason.value.trim() || !supplier.value) return
  const id = props.caseId
  const body = { expected_revision: props.revision, expected_checklist_version_id: data.value?.checklist_version_id,
    expected_item_binding_version_id: data.value?.item_binding_version_id,
    kind: kind.value, supplier: supplier.value,
    criterion_id: kind.value === 'criterion' ? criterionId.value : null, outcome: outcome.value,
    reason: reason.value.trim(), evidence_refs: kind.value === 'criterion' ? refs.value : [],
    ...(kind.value === 'criterion' && enterFact.value ? { fact_value: factValue.value, fact_unit: factUnit.value } : {}) }
  requestKey ??= crypto.randomUUID()
  saving.value = true; error.value = ''
  try {
    await apiRequest(`/cases/${id}/assessment`, accessToken, { method: 'POST', body: JSON.stringify(body), headers: { 'Idempotency-Key': requestKey } })
    if (id !== props.caseId) return
    reason.value = ''; enterFact.value = false; requestKey = null
    await load()
  } catch (e) {
    if (id === props.caseId) error.value = e instanceof Error && e.message === 'assessment_fact'
      ? '录入事实未通过原文校验，请核对值、单位和所选来源；也可以只保存人工意见。'
      : e instanceof Error && e.message === 'assessment_binding_required' ? '计算前请先确认资料与品目的对应范围。'
      : e instanceof Error && e.message === 'assessment_fact_conflict' ? '人工意见与所录事实的规则计算相反，请核对后提交。'
      : '保存未完成，请核对任务版本和原文依据后重试。'
  } finally { saving.value = false }
}
async function download(format: 'json' | 'xlsx') {
  try {
    const token = await accessToken()
    const response = await fetch(`/api/v1/cases/${props.caseId}/assessment/export?format=${format}`, { headers: { Authorization: `Bearer ${token}` }, credentials: 'omit', cache: 'no-store' })
    if (!response.ok) throw new Error('export_failed')
    const url = URL.createObjectURL(await response.blob()), link = document.createElement('a')
    link.href = url; link.download = `采购人工处理记录.${format}`
    document.body.appendChild(link); link.click(); link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch { error.value = '导出未完成，请重试。' }
}
function showSource(id: string) {
  if (data.value?.snapshot_id) emit('openEvidence', { caseId: props.caseId, snapshotId: data.value.snapshot_id, evidenceId: id })
}
</script>

<template>
  <details class="procurement-review" :open="opened" @toggle="toggle">
    <summary>人工复核与供应商处理</summary>
    <p class="state-note">人工意见与自动审查结果分别保存。更新资料或要求后，旧意见进入历史，需要重新核对；自动处理未完成的状态继续保留。</p>
    <p v-if="loading" role="status">正在读取处理记录…</p>
    <p v-if="error" role="alert">{{ error }} <button class="text-button" @click="load">刷新记录</button></p>
    <template v-if="data">
      <form v-if="writable" class="assessment-form" @submit.prevent="save">
        <label>处理对象<select v-model="kind" class="field-control"><option value="criterion">逐项人工复核</option><option value="supplier">本次供应商处理</option></select></label>
        <label>供应商<select v-model="supplier" class="field-control"><option v-for="v in data.suppliers" :key="v.handle" :value="v.handle">{{ v.name }}</option></select></label>
        <template v-if="kind === 'criterion'">
          <label>核对项<select v-model="criterionId" class="field-control"><option v-for="c in data.criteria.filter(c => c.enabled)" :key="c.criterion_id" :value="c.criterion_id">{{ c.name }}</option></select></label>
          <p v-if="selectedCriterion" class="state-note">{{ ruleSummary(selectedCriterion.rule) }}</p>
          <p v-else class="state-note">请先在审查清单中保存并确认本次要求。</p>
        </template>
        <label>处理意见<select v-model="outcome" class="field-control"><option v-for="value in kind === 'criterion' ? ['needs_information', 'satisfied', 'not_satisfied'] : ['pending', 'continue', 'rejected']" :key="value" :value="value">{{ names[value] }}</option></select></label>
        <template v-if="kind === 'criterion'">
          <label>原文依据<select v-model="documentId" class="field-control" @change="sources()"><option value="">选择供应商资料</option><option v-for="d in files" :key="d.id" :value="d.id">{{ d.original_name }}</option></select></label>
          <div v-if="evidence.length" class="assessment-sources">
            <label v-for="s in evidence" :key="s.id"><input v-model="refs" type="checkbox" :value="s.id" :disabled="refs.length >= 4 && !refs.includes(s.id)" /><span>{{ s.sheet ? `${s.sheet} ${s.cell ?? ''}` : `第 ${(s.page_idx ?? 0) + 1} 页` }} · {{ s.source_text.slice(0, 240) }}</span><button class="text-button" type="button" @click="showSource(s.id)">查看原文</button></label>
            <button v-if="hasMore" class="text-button" type="button" @click="sources(true)">继续读取原文</button>
          </div>
          <p class="state-note">明确符合或不符时请选择原文；缺少资料时选择“待澄清或补充”，说明需要补什么。</p>
          <label class="assessment-toggle"><input v-model="enterFact" type="checkbox" />同时录入原文事实并按规则计算</label>
          <div v-if="enterFact" class="assessment-fact">
            <label>原文记载的值<select v-if="selectedCriterion?.rule.type === 'presence'" v-model="factValue" class="field-control"><option value="">请选择</option><option value="true">明确已提供</option><option value="false">明确未提供</option></select><input v-else v-model="factValue" class="field-control" maxlength="500" /></label>
            <label v-if="['numeric', 'money', 'duration'].includes(selectedCriterion?.rule.type ?? '')">原文单位<input v-model="factUnit" class="field-control" maxlength="120" placeholder="例如：箱、元/台、天" /></label>
          </div>
        </template>
        <label class="assessment-reason">理由或待补充的问题<textarea v-model="reason" class="field-control" maxlength="2000" required /></label>
        <button class="button button-primary" :disabled="saving || !supplier || !reason.trim() || (kind === 'criterion' && (!criterionId || (outcome !== 'needs_information' && !refs.length)))">{{ saving ? '正在保存…' : '保存处理意见' }}</button>
      </form>
      <div class="assessment-export"><button class="text-button" @click="download('xlsx')">导出处理记录 Excel</button><button class="text-button" @click="download('json')">导出 JSON</button></div>
      <p v-if="!data.records.length" class="state-note">尚无人工处理记录。</p>
      <article v-for="r in data.records" :key="r.id" class="assessment-record">
        <strong>{{ r.kind === 'task' ? '采购任务' : vendorName(r.supplier) }} · {{ r.kind === 'supplier' ? '供应商处理' : r.kind === 'task' ? '任务状态' : r.criterion_name }} · {{ names[r.outcome] }}</strong>
        <span v-if="!r.is_current" class="state-pill status-historical">{{ r.is_latest ? '历史意见 · 需重新核对' : '已更新的意见' }}</span>
        <p>{{ r.reason }}</p><p v-if="r.calculated_status">人工录入事实的规则计算：{{ r.calculated_status }}（不改变原自动报告）</p>
        <p v-for="s in r.evidence" :key="s.id" class="state-note">{{ s.original_name }} · {{ s.sheet }} {{ s.cell }} · {{ s.quote }}</p>
        <small>已记录处理人与时间 · {{ new Date(r.created_at).toLocaleString('zh-CN') }}</small>
      </article>
    </template>
  </details>
</template>

<style scoped>
.procurement-review { border: 1px solid var(--border-subtle); border-radius: var(--radius-md); padding: 16px; margin-bottom: 22px; background: var(--bg-surface); }
.procurement-review summary { font-weight: 600; cursor: pointer; }
.assessment-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin: 16px 0; }
.assessment-form > label { display: grid; gap: 6px; }
.assessment-form > p, .assessment-sources, .assessment-reason, .assessment-fact, .assessment-toggle { grid-column: 1 / -1; }
.assessment-form .assessment-toggle { display: flex; align-items: center; gap: 8px; }
.assessment-sources { max-height: 300px; overflow: auto; display: grid; gap: 10px; }
.assessment-sources label { display: flex; align-items: start; gap: 8px; }
.assessment-fact { display: flex; gap: 16px; flex-wrap: wrap; }
.assessment-fact label { flex: 1; min-width: min(160px, 100%); }
.assessment-reason textarea { min-height: 80px; }
.assessment-record { padding: 16px 0; border-top: 1px solid var(--border-subtle); overflow-wrap: anywhere; }
.assessment-record p { white-space: pre-wrap; }
.assessment-export { display: flex; flex-wrap: wrap; gap: 16px; margin: 16px 0; }
@media (max-width: 600px) { .assessment-form { grid-template-columns: 1fr; } }
</style>
