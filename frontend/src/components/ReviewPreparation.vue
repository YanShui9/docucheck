<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { apiRequest } from '../api'
import type { ChecklistView, DocumentsResult, ReviewContext } from '../api'
import { accessToken } from '../auth'
import { fetchItemBindings } from '../itemBindings'
import type { ItemBindingView } from '../itemBindings'
import { rangeLabel } from '../itemBindingForm'
import { ruleSummary } from '../ruleSummary'

const props = defineProps<{ caseId: string; revision: number; canWrite: boolean; busy?: boolean;
  checklistChanges?: Record<string, number>; bindingChanges?: Record<string, number> }>()
const emit = defineEmits<{ close: []; documents: []; checklist: [target: { caseId: string; snapshotId: string }]; start: [context: ReviewContext] }>()
const documents = ref<DocumentsResult | null>(null)
const checklist = ref<ChecklistView | null>(null)
const bindings = ref<ItemBindingView | null>(null)
const loading = ref(true)
const error = ref('')
let generation = 0
const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
const definition = computed(() => checklist.value?.confirmed_version?.definition)
const criteria = computed(() => definition.value?.criteria.filter(c => c.enabled) ?? [])
const entries = computed(() => {
  const version = bindings.value?.current_version
  return bindings.value?.state === 'confirmed' && version?.checklist_version_id === checklist.value?.confirmed_version?.id
    && version ? version.payload.entries : []
})
const supplierDocuments = computed(() => documents.value?.documents.filter(d => d.role !== 'requirement') ?? [])
const requirementsReady = computed(() => !!checklist.value?.execution_available && criteria.value.length > 0)
const materialsReady = computed(() => supplierDocuments.value.length > 0 && documents.value?.documents.every(d => ['complete', 'partial'].includes(d.parse_status)))
const ready = computed(() => !loading.value && !error.value && requirementsReady.value && materialsReady.value && entries.value.length > 0)
function itemName(id: string) { return definition.value?.items.find(i => i.item_id === id)?.name ?? id }
function ranges(documentId: string) { return entries.value.filter(e => e.document_id === documentId) }
function exclusions(documentId: string) {
  return bindings.value?.current_version?.payload.exclusions?.filter(e => e.document_id === documentId).map(e => e.page).join('、')
}
async function load() {
  const version = ++generation
  loading.value = true; error.value = ''; documents.value = null; checklist.value = null; bindings.value = null
  try {
    const data = await apiRequest<DocumentsResult>(`/cases/${props.caseId}/documents`, accessToken)
    if (version !== generation) return
    if (data.case_id !== props.caseId || data.revision !== props.revision) throw new Error('revision_conflict')
    documents.value = data
    if (!data.snapshot_id) return
    const [rules, scope] = await Promise.all([
      apiRequest<ChecklistView>(`/cases/${props.caseId}/snapshots/${data.snapshot_id}/checklist`, accessToken),
      fetchItemBindings(props.caseId, data.snapshot_id, accessToken),
    ])
    if (version !== generation) return
    if (rules.case_id !== props.caseId || scope.case_id !== props.caseId || rules.snapshot_id !== data.snapshot_id
      || scope.snapshot_id !== data.snapshot_id || !rules.is_current_snapshot || rules.revision !== data.revision) throw new Error('revision_conflict')
    checklist.value = rules; bindings.value = scope
  } catch (reason) {
    if (version !== generation) return
    documents.value = null; checklist.value = null; bindings.value = null
    error.value = reason instanceof Error && reason.message === 'revision_conflict'
      ? '资料版本已变化，请刷新任务后重新准备核验。' : '暂时无法读取核验准备信息，请检查权限或连接后重试。'
  } finally { if (version === generation) loading.value = false }
}
function start() {
  if (!ready.value || !props.canWrite || props.busy) return
  emit('start', { expected_revision: documents.value!.revision,
    expected_checklist_version_id: checklist.value!.confirmed_version!.id,
    expected_item_binding_version_id: bindings.value!.current_version!.id })
}
function editChecklist() {
  if (!documents.value?.snapshot_id) return
  emit('checklist', { caseId: props.caseId, snapshotId: documents.value.snapshot_id }); emit('close')
}
watch(() => [props.caseId, props.revision, props.checklistChanges, props.bindingChanges], load, { immediate: true })
onUnmounted(() => { ++generation })
</script>

<template>
  <DialogRoot :open="true" @update:open="!$event && emit('close')">
    <DialogPortal>
      <DialogOverlay class="confirm-overlay" />
      <DialogContent class="confirm-card review-preparation" aria-label="核验准备" @close-auto-focus.prevent="opener?.focus()">
        <header class="preparation-header">
          <div><DialogTitle as="h2">核对好，再开始</DialogTitle>
            <DialogDescription class="preparation-description">查看本次采用的要求与资料范围，已确认的内容会直接沿用。</DialogDescription>
          </div>
          <button class="text-button preparation-close" aria-label="关闭核验准备" @click="emit('close')">×</button>
        </header>
        <div class="preparation-body">
        <p v-if="loading" role="status">正在读取当前要求与资料…</p>
        <div v-else-if="error" role="alert"><p>{{ error }}</p><button class="text-button" @click="load">重新读取</button></div>
        <template v-else>
          <div class="preparation-summary"><span>资料版本 v{{ documents?.revision }}</span><span>{{ criteria.length }} 项要求</span><span>{{ supplierDocuments.length }} 份供应商资料</span></div>
          <section class="preparation-section">
            <div class="preparation-section-head"><h3>采购要求</h3><button class="text-button" :disabled="!canWrite || busy || !documents?.snapshot_id" @click="editChecklist">{{ requirementsReady ? '查看与调整' : '去确认要求' }} ↗</button></div>
            <ul v-if="requirementsReady" class="preparation-requirements">
              <li v-for="criterion in criteria" :key="criterion.criterion_id"><div class="preparation-row-head"><strong>{{ itemName(criterion.item_id) }} · {{ criterion.name }}</strong><span class="status-cell status-pass">{{ criterion.required ? '已确认' : '已确认 · 可选' }}</span></div><p>{{ ruleSummary(criterion.rule) }}</p><p v-if="criterion.conditions.length" class="preparation-condition">适用条件：{{ criterion.conditions.join('；') }}</p></li>
            </ul>
            <p v-else class="state-note">尚无可执行的确认要求。先确认本次要核对的内容，资料分析仍可继续。</p>
            <p v-if="checklist?.state === 'partially_confirmed'" class="state-note">本次只执行以上已确认并启用的要求，其余草稿不参与。</p>
          </section>
          <section class="preparation-section">
            <div class="preparation-section-head"><h3>供应商与资料范围</h3><button class="text-button" :disabled="busy" @click="emit('documents'); emit('close')">{{ entries.length ? '查看资料' : '去确认对应' }} ↗</button></div>
            <ul v-if="supplierDocuments.length" class="preparation-files">
              <li v-for="file in supplierDocuments" :key="file.id"><div class="preparation-row-head"><strong>{{ file.supplier_name ?? file.supplier_handle }}<span>{{ file.original_name }}</span></strong><span class="status-cell" :class="`status-${file.parse_status}`">{{ file.parse_status === 'complete' ? '解析完成' : file.parse_status === 'partial' ? '部分解析' : '未完成' }}</span></div>
                <p v-for="(entry, index) in ranges(file.id)" :key="index">{{ itemName(entry.item_id) }} · {{ rangeLabel(entry.selector) }}</p>
                <p v-if="!ranges(file.id).length" class="preparation-condition">未确认对应范围，可能导致核验未完成</p>
                <p v-if="exclusions(file.id)" class="preparation-condition">排除第 {{ exclusions(file.id) }} 页</p>
                <p v-if="file.parse_status !== 'complete'" class="preparation-condition">{{ file.parse_status === 'partial' ? '解析不完整，核验可能保留未完成项' : '资料尚未解析完成' }}</p>
              </li>
            </ul>
            <p v-else class="state-note">尚无供应商资料，请先添加报价或产品说明。</p>
            <p v-if="supplierDocuments.length && !entries.length" class="state-note">请先确认资料与采购品目的对应范围。</p>
          </section>
          <p class="preparation-status" :class="{ ready }">{{ ready ? '可开始核验。范围未覆盖或解析不完整的内容，会在结果中保留为未完成。' : '补齐上方待确认内容后，即可开始正式核验。' }}</p>
        </template>
        </div>
        <footer class="preparation-footer"><button class="button button-secondary" @click="emit('close')">继续分析</button><button class="button button-primary" data-test="start-prepared-review" :disabled="!ready || !canWrite || busy" @click="start">开始正式核验 →</button></footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.review-preparation { width: min(640px, calc(100% - 24px)); padding: 0; display: flex; flex-direction: column; overflow: hidden; box-shadow: var(--shadow-raised); }
.preparation-header, .preparation-section-head, .preparation-footer, .preparation-summary, .preparation-row-head {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
}
.preparation-header, .preparation-footer { flex-shrink: 0; padding: 16px 22px; }
.preparation-header { border-bottom: 1px solid var(--border-subtle); }
.preparation-header h2 { margin: 0 0 4px; font: 650 var(--text-heading) var(--font-editorial); }
.review-preparation .preparation-description { margin: 0; color: var(--ink-muted); }
.preparation-close { font-size: 24px; width: 34px; height: 34px; align-self: flex-start; flex: none; }
.preparation-body { overflow-y: auto; min-height: 0; padding: 0 22px 12px; overscroll-behavior: contain; }
.preparation-body > [role="status"], .preparation-body > [role="alert"] { margin-block: 16px 8px; }
.preparation-summary { justify-content: flex-start; flex-wrap: wrap; padding: 16px 0; color: var(--ink-muted); font-size: var(--text-sm); }
.preparation-summary span + span { border-inline-start: 1px solid var(--border-subtle); padding-inline-start: 10px; }
.preparation-section { padding: 14px 0; border-top: 1px solid var(--border-subtle); }
.preparation-section-head { margin-bottom: 8px; flex-wrap: wrap; }
.preparation-section-head h3 { margin: 0; font-size: var(--text-body); }
.preparation-section-head button { min-height: 32px; font-size: var(--text-sm); }
.preparation-requirements, .preparation-files { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.preparation-section li { padding: 10px 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); background: var(--bg-canvas); }
.preparation-row-head { align-items: flex-start; }
.preparation-row-head strong { font-size: var(--text-body); font-weight: 600; overflow-wrap: anywhere; }
.preparation-row-head strong span { display: block; margin-top: 3px; font-size: var(--text-sm); font-weight: 400; color: var(--ink-muted); }
.preparation-row-head .status-cell { flex: none; }
.preparation-section li p { margin: 3px 0 0; color: var(--ink-secondary); }
.review-preparation .preparation-condition { color: var(--status-conflict-ink); }
.review-preparation .preparation-status { margin: 0; border: 1px solid var(--status-conflict-border); background: var(--status-conflict-bg); color: var(--status-conflict-ink); padding: 11px 12px; border-radius: var(--radius-sm); }
.review-preparation .preparation-status.ready { border-color: var(--status-pass-border); background: var(--status-pass-bg); color: var(--status-pass-ink); }
.preparation-footer { justify-content: flex-end; border-top: 1px solid var(--border-subtle); }
@media (max-width: 760px) {
  .preparation-header, .preparation-body, .preparation-footer { padding-inline: 14px; }
  .preparation-row-head { flex-wrap: wrap; }
  .preparation-footer { flex-wrap: wrap; }
  .preparation-footer button { flex: 1; min-height: 40px; }
}
</style>
