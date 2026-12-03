<script setup lang="ts">
import ErrorNotice from './ErrorNotice.vue'
import { computed, defineAsyncComponent, nextTick, onUnmounted, ref, watch } from 'vue'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { accessToken } from '../auth'
import { apiRequest, readOriginal } from '../api'
import type { DocumentRecord, DocumentsResult, EvidenceRecord } from '../api'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

const props = defineProps<{
  target: { caseId: string; snapshotId: string; evidenceId: string } | null
  documentTarget?: { caseId: string; snapshotId: string; documentId: string } | null
  width: number
}>()
const SpreadsheetPreview = defineAsyncComponent(() => import('./SpreadsheetPreview.vue'))
const emit = defineEmits<{ close: []; settled: []; openDocument: [target: { caseId: string; snapshotId: string; documentId: string }] }>()
const evidence = ref<EvidenceRecord | null>(null)
const document = ref<DocumentRecord | null>(null)
const original = ref<Blob | null>(null)
const loading = ref(false)
const error = ref('')
const copyStatus = ref('')
const fileType = computed(() => document.value?.original_name.toLowerCase().endsWith('.pdf') ? 'PDF' : 'XLSX')
const evidenceLocation = computed(() => {
  const record = evidence.value
  if (!record) return ''
  if (record.page_idx != null) return `第 ${record.page_idx + 1} 页`
  return [record.sheet, record.cell].filter(Boolean).join('!')
})
const canvas = ref<HTMLCanvasElement | null>(null)
const page = ref(1)
const pageCount = ref(0)
const sheetWindow = ref<{ sheet: string; cell: string; rows: {
  number: number; cells: { address: string; text: string; highlight: boolean }[]
}[] } | null>(null)
let pdf: pdfjs.PDFDocumentProxy | null = null
let pdfTask: pdfjs.PDFDocumentLoadingTask | null = null
let renderTask: pdfjs.RenderTask | null = null
let sequence = 0
let renderVersion = 0

async function renderPage() {
  const current = sequence
  const currentRender = ++renderVersion
  if (!pdf) return
  await nextTick()
  const surface = canvas.value
  if (!surface) return
  renderTask?.cancel()
  try { await renderTask?.promise } catch { /* A newer page replaced this render. */ }
  if (current !== sequence || currentRender !== renderVersion || !pdf || !canvas.value) return
  const pdfPage = await pdf.getPage(page.value)
  if (current !== sequence || currentRender !== renderVersion) return
  const initial = pdfPage.getViewport({ scale: 1 })
  const availableWidth = surface.parentElement?.parentElement?.clientWidth ?? props.width
  const scale = Math.min(2, Math.max(0.3, (availableWidth - 32) / initial.width))
  const viewport = pdfPage.getViewport({ scale })
  const ratio = Math.min(window.devicePixelRatio || 1, 2)
  surface.width = Math.round(viewport.width * ratio)
  surface.height = Math.round(viewport.height * ratio)
  surface.style.width = `${viewport.width}px`
  surface.style.height = `${viewport.height}px`
  const context = surface.getContext('2d')
  if (!context) throw new Error('canvas_unavailable')
  renderTask = pdfPage.render({ canvas: surface, canvasContext: context, viewport,
    transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0] })
  await renderTask.promise
}

async function safelyRenderPage() {
  const current = sequence
  try { await renderPage() } catch (reason) {
    if (current !== sequence) return
    if (reason instanceof Error && reason.name === 'RenderingCancelledException') return
    error.value = reason instanceof Error ? reason.message : String(reason)
  }
}

function changePage(delta: number) {
  page.value = Math.min(pageCount.value, Math.max(1, page.value + delta))
  void safelyRenderPage()
}

async function loadEvidence() {
  const target = props.target ?? props.documentTarget
  const current = ++sequence
  renderVersion += 1
  renderTask?.cancel()
  renderTask = null
  if (pdfTask) { void pdfTask.destroy(); pdfTask = null; pdf = null }
  evidence.value = null
  document.value = null
  original.value = null
  sheetWindow.value = null
  pageCount.value = 0
  error.value = ''
  copyStatus.value = ''
  if (!target) return
  loading.value = true
  try {
    const [record, documents] = await Promise.all([
      'evidenceId' in target ? apiRequest<EvidenceRecord>(
        `/cases/${target.caseId}/snapshots/${target.snapshotId}/evidence/${target.evidenceId}`,
        accessToken) : Promise.resolve(null),
      apiRequest<DocumentsResult>(
        `/cases/${target.caseId}/snapshots/${target.snapshotId}/documents`, accessToken),
    ])
    if (current !== sequence) return
    const found = documents.documents.find(item => item.id === (record?.document_id ?? ('documentId' in target ? target.documentId : null)))
    if (!found) throw new Error('document_not_found')
    evidence.value = record
    document.value = found
    const blob = await readOriginal(target.caseId, target.snapshotId, found.id, accessToken)
    if (current !== sequence) return
    original.value = blob
    if (found.original_name.toLowerCase().endsWith('.pdf')) {
      const bytes = new Uint8Array(await blob.arrayBuffer())
      if (current !== sequence) return
      const task = pdfjs.getDocument({ data: bytes })
      pdfTask = task
      const loaded = await task.promise
      if (current !== sequence) { void task.destroy(); return }
      pdf = loaded
      pageCount.value = loaded.numPages
      page.value = Math.min((record?.page_idx ?? 0) + 1, loaded.numPages)
    } else if (record?.sheet && record.cell) {
      const query = new URLSearchParams({ sheet: record.sheet, cell: record.cell })
      const windowResult = await apiRequest<typeof sheetWindow.value>(
        `/cases/${target.caseId}/snapshots/${target.snapshotId}/documents/`
          + `${found.id}/original/sheet-window?${query}`, accessToken)
      if (current !== sequence) return
      sheetWindow.value = windowResult
    }
  } catch (reason) {
    if (current === sequence) error.value = reason instanceof Error ? reason.message : '无法读取原件'
  } finally {
    if (current === sequence) {
      loading.value = false
      if (pdf) void safelyRenderPage()
      await nextTick()
      if (current === sequence) emit('settled')
    }
  }
}

function download() {
  if (!original.value || !document.value) return
  const url = URL.createObjectURL(original.value)
  const link = window.document.createElement('a')
  link.href = url
  link.download = document.value.original_name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

async function copyExcerpt() {
  if (!evidence.value?.source_text || !document.value) return
  const current = sequence
  const caption = [document.value.original_name, evidenceLocation.value].filter(Boolean).join(' · ')
  try {
    await navigator.clipboard.writeText(`${caption}\n${evidence.value.source_text}`)
    if (current === sequence) copyStatus.value = '已复制摘录'
  } catch {
    if (current === sequence) copyStatus.value = '复制未完成，可选中摘录手动复制。'
  }
}

function highlightStyle(): Record<string, string> {
  const box = evidence.value?.bbox
  if (!box || evidence.value?.page_idx !== page.value - 1) return { display: 'none' }
  return { left: `${box[0] * 100}%`, top: `${box[1] * 100}%`,
    width: `${(box[2] - box[0]) * 100}%`, height: `${(box[3] - box[1]) * 100}%` }
}

watch(() => [props.target, props.documentTarget], () => { void loadEvidence() }, { immediate: true })
onUnmounted(() => { sequence++; renderVersion++; renderTask?.cancel(); if (pdfTask) void pdfTask.destroy() })
</script>

<template>
  <section class="evidence-panel" aria-label="原文证据" @keydown.esc.stop.prevent="emit('close')">
    <header class="original-header">
      <span v-if="document" class="original-file-icon">{{ fileType }}</span>
      <div class="original-heading"><span>{{ target ? '引用原文' : '文件预览' }} <span class="original-readonly">只读</span></span><h2>{{ document?.original_name ?? '正在打开文件…' }}</h2></div>
      <button class="original-close" type="button" aria-label="关闭证据面板" @click="emit('close')">×</button>
    </header>
    <div v-if="!target && !documentTarget" class="evidence-empty"><strong>选择一处来源</strong><p>点击“查看来源”，即可对照原件。</p></div>
    <div v-else-if="loading" class="loading-state original-loading" role="status"><span class="original-loading-icon" aria-hidden="true" />正在读取原始文件…</div>
    <ErrorNotice v-else-if="error" message="暂时无法打开文件，可以重试。" :details="error">
      <button type="button" class="text-button" @click="loadEvidence">重试读取</button>
    </ErrorNotice>
    <template v-else-if="document && original">
      <div class="original-toolbar">
        <span class="original-location" v-if="evidence">{{ evidenceLocation }} <span>· 引用位置</span></span>
        <span v-else class="original-location">{{ document.supplier_name ?? '采购资料' }} <span>· 原始文件</span></span>
        <div class="original-actions">
          <span v-if="copyStatus" class="original-copy-status" role="status">{{ copyStatus }}</span>
          <button v-if="evidence?.source_text" class="button button-ghost" data-test="copy-excerpt" type="button" @click="copyExcerpt">复制摘录</button>
          <button class="button button-secondary" type="button" @click="download">↓ 下载原件</button>
        </div>
      </div>
      <div v-if="evidence" class="original-citation"><span>引用内容</span><blockquote class="evidence-quote">{{ evidence.source_text }}</blockquote></div>
      <template v-if="pdf">
        <div class="page-controls"><button type="button" class="text-button" :disabled="page <= 1" @click="changePage(-1)">上一页</button>
          <span>第 {{ page }} / {{ pageCount }} 页</span>
          <button type="button" class="text-button" :disabled="page >= pageCount" @click="changePage(1)">下一页</button></div>
        <div class="pdf-scroll"><div class="pdf-page"><canvas ref="canvas" aria-label="PDF 原件页面" />
          <div class="pdf-highlight" :style="highlightStyle()" aria-hidden="true" /></div></div>
        <p v-if="evidence?.bbox" class="context-help">框线标示引用区域，可翻页查看完整文档。</p>
      </template>
      <div v-else-if="evidence" class="sheet-location"><div class="sheet-location-heading"><strong>{{ evidence.sheet }}!{{ evidence.cell }}</strong><span>高亮单元格为引用来源</span></div>
        <div v-if="sheetWindow" class="sheet-table-scroll" tabindex="0" aria-label="引用单元格区域，可横向滚动"><table class="sheet-window" aria-label="原件单元格邻域">
          <tbody><tr v-for="row in sheetWindow.rows" :key="row.number">
            <th scope="row">{{ row.number }}</th>
            <td v-for="cell in row.cells" :key="cell.address"
                :class="{ 'sheet-cell-target': cell.highlight }"
                :title="cell.address"><small>{{ cell.address }}</small>{{ cell.text }}</td>
          </tr></tbody>
        </table></div>
        <button v-if="target && documentTarget !== undefined" class="text-button original-expand" type="button" @click="emit('openDocument', { caseId: target.caseId, snapshotId: target.snapshotId, documentId: document.id })">查看完整工作簿 ↗</button>
      </div>
      <SpreadsheetPreview v-else :blob="original" />
      <details class="original-verification"><summary>文件校验信息</summary><div>快照 {{ (target ?? documentTarget)?.snapshotId }}<br />SHA-256 {{ document.source_sha256 }}</div></details>
    </template>
  </section>
</template>
