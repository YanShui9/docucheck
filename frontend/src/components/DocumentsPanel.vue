<script setup lang="ts">
import ErrorNotice from './ErrorNotice.vue'
import { Button } from './ui/button'
import { computed, defineAsyncComponent, onUnmounted, ref, watch } from 'vue'
import { accessToken } from '../auth'
import { fetchItemBindings } from '../itemBindings'
import type { ItemBindingView } from '../itemBindings'
import type {
  CaseRecord, DocumentRecord, DocumentsResult, SnapshotRecord,
} from '../api'

const DocumentItemBindings = defineAsyncComponent(() => import('./DocumentItemBindings.vue'))

const props = defineProps<{
  selectedCase: CaseRecord | null
  documents: DocumentsResult | null
  snapshots: SnapshotRecord[]
  nextSnapshotBefore: number | null
  loadingOlder: boolean
  selectedHistoryId: string | null
  historyDocuments: DocumentsResult | null
  historyLoading: boolean
  historyError: string
  canWrite: boolean
  busy: boolean
  refreshKey?: number
  bindingRefreshKey?: number
  notifyBindingsConfirmed?: (target: { caseId: string; snapshotId: string }) => void
}>()

const emit = defineEmits<{
  upload: [payload: {
    file: File
    role: DocumentRecord['role']
    supplierHandle: string
    supplierName: string
    modelName: string
    uploadMode: 'append' | 'replace'
    replaceDocumentId: string
  }]
  selectHistory: [snapshotId: string | null]
  loadOlderSnapshots: []
  refreshDocuments: []
  bindingsConfirmed: [target: { caseId: string; snapshotId: string }]
  openDocument: [target: { caseId: string; snapshotId: string; documentId: string }]
}>()

const fileInput = ref<HTMLInputElement | null>(null)
const selectedFile = ref<File | null>(null)
const draggingFile = ref(false)
function previewDocument(documentId: string) {
  if (props.selectedCase && shownDocuments.value?.snapshot_id) emit('openDocument', {
    caseId: props.selectedCase.id, snapshotId: shownDocuments.value.snapshot_id, documentId,
  })
}
const uploadSection = ref<HTMLDetailsElement | null>(null)
function openUpload() {
  if (uploadSection.value) { uploadSection.value.open = true; uploadSection.value.scrollIntoView?.({ block: 'nearest' }) }
}
const role = ref<DocumentRecord['role']>('requirement')
const supplierHandle = ref('')
const supplierName = ref('')
const modelName = ref('')
const uploadMode = ref<'append' | 'replace'>('append')
const replaceDocumentId = ref('')
const replaceable = computed(() => (props.documents?.documents ?? []).filter(d =>
  d.role === role.value && (d.supplier_handle ?? '') === (needsSupplier.value ? supplierHandle.value.trim() : '')))
watch([role, supplierHandle, uploadMode], () => { replaceDocumentId.value = '' })
const localError = ref('')
const needsSupplier = computed(() => role.value !== 'requirement')
const shownDocuments = computed(() =>
  props.selectedHistoryId ? props.historyDocuments : props.documents)
const isHistorical = computed(() => props.selectedHistoryId !== null)
const shownRevision = computed(() => isHistorical.value
  ? props.snapshots.find(snapshot => snapshot.id === props.selectedHistoryId)?.revision ?? props.historyDocuments?.revision ?? '…'
  : props.documents?.revision)
const bindingView = ref<ItemBindingView | null>(null)
const bindingLoading = ref(false)
const bindingError = ref(false)
const bindingDocumentId = ref<string | null>(null)
const bindingDocument = computed(() => shownDocuments.value?.documents.find(document => document.id === bindingDocumentId.value) ?? null)
let bindingGeneration = 0

async function refreshBindings() {
  const current = ++bindingGeneration
  const data = shownDocuments.value
  bindingView.value = null; bindingError.value = false; bindingLoading.value = false
  if (!data?.snapshot_id || !data.documents.some(document => document.role !== 'requirement') || !props.selectedCase) return
  bindingLoading.value = true
  try {
    const result = await fetchItemBindings(props.selectedCase.id, data.snapshot_id, accessToken)
    if (current === bindingGeneration) {
      if (result.case_id !== props.selectedCase?.id || result.snapshot_id !== data.snapshot_id) throw new Error('binding_scope')
      bindingView.value = result
    }
  } catch { if (current === bindingGeneration) bindingError.value = true }
  finally { if (current === bindingGeneration) bindingLoading.value = false }
}
function bindingLabel(documentId: string): string {
  if (bindingLoading.value) return '正在读取对应状态…'
  if (bindingError.value) return '对应状态暂时无法读取'
  if (isHistorical.value || bindingView.value?.state === 'stale') return '历史对应关系，仅供追溯'
  const count = bindingView.value?.current_version?.payload.entries.filter(entry => entry.document_id === documentId).length ?? 0
  return count ? `已确认 ${count} 个对应范围` : '尚未确认对应品目'
}
function bindingsConfirmed(target: { caseId: string; snapshotId: string }) {
  if (target.caseId !== props.selectedCase?.id || target.snapshotId !== props.documents?.snapshot_id) return
  void refreshBindings()
  emit('bindingsConfirmed', target)
}
watch([() => props.selectedCase?.id, () => shownDocuments.value?.snapshot_id, () => shownDocuments.value?.revision,
  () => props.refreshKey],
() => { bindingDocumentId.value = null; void refreshBindings() }, { immediate: true })
watch(() => shownDocuments.value?.documents.map(document => document.parse_status).join(','), () => { void refreshBindings() })
watch(() => props.bindingRefreshKey, () => { void refreshBindings() })
onUnmounted(() => { bindingGeneration++ })

watch([() => props.selectedCase?.id, () => props.documents?.revision, () => props.canWrite], clearFile)

function clearFile() {
  if (fileInput.value) fileInput.value.value = ''
  selectedFile.value = null
  draggingFile.value = false
  localError.value = ''
}

function chooseFile() {
  selectedFile.value = fileInput.value?.files?.[0] ?? null
  localError.value = ''
}

function dragOver(event: DragEvent) {
  if (props.busy || !props.canWrite || !event.dataTransfer?.types.includes('Files')) return
  event.dataTransfer.dropEffect = 'copy'
  draggingFile.value = true
}

function dropFile(event: DragEvent) {
  draggingFile.value = false
  if (props.busy || !props.canWrite || !props.selectedCase) return
  const files = event.dataTransfer?.files
  if (!files?.length) return
  clearFile()
  if (files.length !== 1) { localError.value = '请一次选择一个 PDF 或 XLSX 文件。'; return }
  selectedFile.value = files[0] ?? null
}

function changeHistory(event: Event) {
  const target = event.target as HTMLSelectElement
  emit('selectHistory', target.value || null)
}

function submitUpload() {
  if (props.busy || !props.canWrite || !props.selectedCase) return
  localError.value = ''
  const file = selectedFile.value ?? fileInput.value?.files?.[0]
  if (!file || !/\.(pdf|xlsx)$/i.test(file.name)) {
    localError.value = '请选择 PDF 或 XLSX 文件。'
    return
  }
  if (file.size > 10 * 1024 * 1024) { localError.value = '单文件不能超过 10 MiB。'; return }
  if (needsSupplier.value && (!supplierHandle.value.trim() ||
      !supplierName.value.trim())) {
    localError.value = '供应商资料请填写供应商编号和名称。'
    return
  }
  if (uploadMode.value === 'replace' && !replaceDocumentId.value) { localError.value = '请选择要替换的当前文件。'; return }
  emit('upload', {
    file, role: role.value,
    supplierHandle: supplierHandle.value,
    supplierName: supplierName.value,
    modelName: modelName.value,
    uploadMode: uploadMode.value, replaceDocumentId: replaceDocumentId.value,
  })
}

const statusLabels: Record<string, string> = {
  pending: '待解析', processing: '解析中', complete: '解析完成',
  partial: '部分解析', failed: '解析失败',
}
const roleLabels: Record<string, string> = {
  requirement: '需求或订单', quote: '供应商报价', spec: '产品说明或资质',
}

function statusLabel(status: string): string {
  return statusLabels[status] ?? status
}

function roleLabel(value: string): string {
  return roleLabels[value] ?? value
}
const isPdf = (name: string) => /\.pdf$/i.test(name)
</script>

<template>
  <section class="documents-page" aria-labelledby="documents-title">
    <div class="section-head">
      <div>
        <h2 id="documents-title">采购资料</h2>
      </div>
      <div class="documents-actions"><span v-if="shownRevision !== undefined" class="revision-tag">资料版本 {{ shownRevision }}</span><Button variant="outline" :disabled="!selectedCase || !canWrite || busy" @click="openUpload">＋ 添加资料</Button></div>
    </div>
    <p class="section-intro">集中查看需求单、供应商报价和产品说明。资料按版本保存，原件保留以便核对。</p>

    <div v-if="!selectedCase" class="empty-state">
      <strong>先创建或选择采购任务</strong>
      <span>资料、对话和审查结果会保存在所选采购任务中。</span>
    </div>
    <template v-else>
      <p v-if="!canWrite" class="state-note">当前项目为只读权限，不能上传或替换资料。</p>
      <details v-else ref="uploadSection" class="upload-section" :open="!documents?.documents.length">
      <summary><span><svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="1.5" aria-hidden="true"><path d="m6 4 4 4-4 4" /></svg>上传采购资料</span><small>PDF / XLSX · 上限 10 MiB</small></summary>
      <form class="upload-grid" @submit.prevent="submitUpload">
        <div class="form-field file-field">
          <input id="document-file" ref="fileInput" type="file" class="sr-only"
                 accept=".pdf,.xlsx,application/pdf,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                 :disabled="busy" @change="chooseFile" />
          <label for="document-file" class="upload-dropzone" :class="{ 'is-dragover': draggingFile, 'is-disabled': busy }"
                 @dragover.prevent="dragOver" @dragleave="draggingFile = false" @drop.prevent="dropFile">
            <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 16V4m-4 4 4-4 4 4M5 15v5h14v-5" /></svg>
            <strong>{{ selectedFile?.name ?? '点击选择文件，或将 PDF / XLSX 拖到这里' }}</strong>
            <span>{{ selectedFile ? '选择资料类型后，点击「上传并解析」' : '上传后会生成新资料版本' }}</span>
          </label>
        </div>
        <div class="form-field">
          <label for="document-role">资料类型</label>
          <select id="document-role" v-model="role" class="field-control" :disabled="busy">
            <option value="requirement">需求单或订单</option>
            <option value="quote">供应商报价</option>
            <option value="spec">产品说明或资质</option>
          </select>
        </div>
        <div v-if="needsSupplier" class="form-field">
          <label for="supplier-handle">供应商编号</label>
          <input id="supplier-handle" v-model="supplierHandle" class="field-control"
                 placeholder="例如 vendor-a，使用字母、数字或短横线" maxlength="64" :disabled="busy" />
        </div>
        <div v-if="needsSupplier" class="form-field">
          <label for="supplier-name">供应商名称</label>
          <input id="supplier-name" v-model="supplierName" class="field-control"
                 placeholder="例如 供应商 A" maxlength="255" :disabled="busy" />
        </div>
        <div v-if="needsSupplier" class="form-field">
          <label for="model-name">产品标识（选填）</label>
          <input id="model-name" v-model="modelName" class="field-control"
                 placeholder="例如品种、款号或型号；同一产品保持一致" maxlength="120" :disabled="busy" />
        </div>
        <div class="form-field">
          <label for="upload-mode">上传方式</label>
          <select id="upload-mode" v-model="uploadMode" class="field-control" :disabled="busy"><option value="append">补充资料（保留当前文件）</option><option value="replace">替换指定文件（旧版保留）</option></select>
        </div>
        <div v-if="uploadMode === 'replace'" class="form-field">
          <label for="replace-document">要替换的当前文件</label>
          <select id="replace-document" v-model="replaceDocumentId" class="field-control" :disabled="busy"><option value="">请选择</option><option v-for="d in replaceable" :key="d.id" :value="d.id">{{ d.original_name }}</option></select>
        </div>
        <p class="state-note">补充文件与原资料共同参与核验；替换只更新所选文件。更新后请重新核对要求与资料范围，旧报告保留原版本。</p>
        <div class="upload-actions">
          <button class="button button-primary" type="submit" :disabled="busy">
            {{ busy ? '正在上传…' : '上传并解析' }}
          </button>
          <span>单文件上限 10 MiB</span>
        </div>
        <p v-if="localError" class="form-error" role="alert">{{ localError }}</p>
      </form>
      </details>

      <div class="document-list-head">
        <div>
          <h3>{{ isHistorical ? '历史资料（只读追溯）' : '当前资料' }}</h3>
          <span>{{ shownDocuments?.documents.length ?? '—' }} 份</span>
        </div>
        <button class="text-button" type="button" :disabled="busy || (isHistorical && historyLoading)"
                @click="emit('refreshDocuments')">刷新状态</button>
        <label v-if="snapshots.length" class="history-picker">
          <span>资料版本</span>
          <select class="field-control" :value="selectedHistoryId ?? ''"
                  @change="changeHistory">
            <option value="">当前版本 {{ documents?.revision ?? 0 }}</option>
            <option v-for="snapshot in snapshots.filter(item => item.revision !== documents?.revision)"
                    :key="snapshot.id" :value="snapshot.id">
              历史版本 {{ snapshot.revision }} · {{ snapshot.document_count }} 份
            </option>
          </select>
        </label>
      </div>
      <p v-if="isHistorical" class="history-notice">
        正在查看历史版本 {{ shownRevision }}。这里仅供追溯；上传和审查始终使用当前版本。
      </p>
      <button v-if="nextSnapshotBefore !== null" class="text-button history-more"
              type="button" :disabled="loadingOlder"
              @click="emit('loadOlderSnapshots')">
        {{ loadingOlder ? '读取中…' : '加载更早版本' }}
      </button>
      <div v-if="isHistorical && historyLoading" class="loading-state" role="status">
        正在读取历史资料…
      </div>
      <ErrorNotice v-else-if="isHistorical && historyError" :message="historyError">
        <button class="text-button" type="button" :disabled="busy" @click="emit('refreshDocuments')">重试</button>
        <button class="text-button" type="button" @click="emit('selectHistory', null)">返回当前版本</button>
      </ErrorNotice>
      <div v-else-if="!shownDocuments?.documents.length" class="empty-state compact">
        <strong>{{ isHistorical ? '该历史版本没有资料' : '还没有资料' }}</strong>
        <span v-if="!isHistorical">上传采购需求后即可继续添加供应商资料。</span>
      </div>
      <div v-else class="document-table">
      <div class="document-list-columns" aria-hidden="true"><span>文件名称</span><span>资料类型</span><span>归属与品目范围</span><span>解析状态</span></div>
      <ul class="document-list">
        <li v-for="document in shownDocuments?.documents" :key="document.id" class="document-row">
          <div class="document-filename">
            <span class="document-icon" :class="isPdf(document.original_name) ? 'document-pdf' : 'document-xlsx'" :title="isPdf(document.original_name) ? 'PDF' : 'XLSX'" aria-hidden="true">
              <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"><path d="M6 3h5l4 4v10H6zM11 3v4h4" /><path v-if="isPdf(document.original_name)" d="M8 10h5m-5 3h4" /><path v-else d="M8 10h5v4H8zM10.5 10v4" /></svg>
            </span>
            <button class="document-name" type="button" :title="document.original_name"
                    @click="previewDocument(document.id)">{{ document.original_name }}</button>
          </div>
          <span class="document-type">{{ roleLabel(document.role) }}</span>
          <div class="document-details">
            <span v-if="document.supplier_handle">{{ document.supplier_name ?? document.supplier_handle }} · {{ document.model_name ? `产品标识 ${document.model_name}` : '未设置产品标识' }}</span>
            <span v-if="document.role !== 'requirement'">{{ bindingLabel(document.id) }}</span>
            <span v-else>买方资料用于整理采购要求</span>
            <div class="document-actions">
            <button class="text-button" type="button" @click="previewDocument(document.id)">查看文件 <span aria-hidden="true">↗</span></button>
            <button v-if="document.role !== 'requirement'" class="text-button binding-document-action" type="button" :disabled="busy"
                    @click="bindingDocumentId = document.id">{{ isHistorical || !canWrite ? '查看品目对应' : '关联采购品目' }}</button>
            </div>
          </div>
          <span class="status-cell" :class="`status-${document.parse_status}`">
            {{ statusLabel(document.parse_status) }}
          </span>
        </li>
      </ul>
      </div>
      <DocumentItemBindings v-if="bindingDocument && shownDocuments?.snapshot_id && selectedCase"
                            :key="`${selectedCase.id}/${shownDocuments.snapshot_id}/${bindingDocument.id}`"
                            :case-id="selectedCase.id" :snapshot-id="shownDocuments.snapshot_id"
                            :revision="shownDocuments.revision" :document="bindingDocument" :can-write="canWrite" :busy="busy"
                            :historical="isHistorical" :refresh-key="refreshKey ?? 0"
                            :notify-confirmed="notifyBindingsConfirmed"
                            @close="bindingDocumentId = null" @confirmed="bindingsConfirmed" />
      <p v-if="!isHistorical && documents?.documents.some(item => item.parse_status === 'pending')" class="state-note">
        有资料等待后台解析。请确认解析服务已启动；页面会自动刷新状态。
      </p>
      <p v-if="!isHistorical && documents?.documents.some(item => item.parse_status === 'partial' || item.parse_status === 'failed')" class="state-note warning">
        部分资料尚未完整解析，后续审查不能把它们当作完整证据。
      </p>
    </template>
  </section>
</template>
