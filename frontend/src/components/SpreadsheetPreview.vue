<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import type { WorkBook } from 'xlsx'
import ErrorNotice from './ErrorNotice.vue'

const props = defineProps<{ blob: Blob }>()
const workbook = shallowRef<WorkBook | null>(null)
const sheetName = ref('')
const page = ref(0)
const error = ref('')
const rowsPerPage = 50
let xlsx: typeof import('xlsx')
const sheet = computed(() => workbook.value?.Sheets[sheetName.value])
const range = computed(() => xlsx && sheet.value?.['!ref'] ? xlsx.utils.decode_range(sheet.value['!fullref'] ?? sheet.value['!ref']) : null)
const totalRows = computed(() => range.value ? Math.min(1000, range.value.e.r + 1) : 0)
const pageCount = computed(() => Math.max(1, Math.ceil(totalRows.value / rowsPerPage)))
const columns = computed(() => range.value ? Array.from({ length: Math.min(30, range.value.e.c + 1) }, (_, column) => xlsx.utils.encode_col(column)) : [])
const clipped = computed(() => range.value && (range.value.e.r >= 1000 || range.value.e.c >= 30))
const rows = computed(() => Array.from({ length: Math.min(rowsPerPage, Math.max(0, totalRows.value - page.value * rowsPerPage)) }, (_, index) => {
  const row = page.value * rowsPerPage + index
  return { number: row + 1, cells: columns.value.map((_, column) => {
    const cell = sheet.value?.[xlsx.utils.encode_cell({ r: row, c: column })]
    return cell?.f ? `=${cell.f}` : String(cell?.w ?? cell?.v ?? '')
  }) }
}))

watch(() => props.blob, async blob => {
  workbook.value = null
  error.value = ''
  try {
    xlsx = await import('xlsx')
    const book = xlsx.read(new Uint8Array(await blob.arrayBuffer()), { type: 'array', cellHTML: false, sheetRows: 1000 })
    if (blob !== props.blob) return
    page.value = 0
    sheetName.value = book.SheetNames[0] ?? ''
    workbook.value = book
  } catch (reason) {
    if (blob === props.blob) error.value = reason instanceof Error ? reason.message : String(reason)
  }
}, { immediate: true })
watch(sheetName, () => { page.value = 0 })
</script>

<template>
  <ErrorNotice v-if="error" message="暂时无法预览此工作簿，可以下载原件查看。" :details="error" />
  <div v-else-if="!workbook" class="loading-state original-loading" role="status">正在打开工作簿…</div>
  <div v-else class="workbook-preview">
    <div class="workbook-toolbar">
      <label>工作表 <select v-model="sheetName" aria-label="选择工作表"><option v-for="name in workbook.SheetNames" :key="name">{{ name }}</option></select></label>
      <span>{{ totalRows }} 行 · {{ columns.length }} 列</span>
    </div>
    <div class="workbook-scroll" :key="`${sheetName}/${page}`" tabindex="0" aria-label="工作表内容，可横向滚动">
      <table class="workbook-grid" aria-label="工作表原始内容">
        <thead><tr><th aria-label="行号" /><th v-for="column in columns" :key="column" scope="col">{{ column }}</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.number"><th scope="row">{{ row.number }}</th><td v-for="(cell, index) in row.cells" :key="index">{{ cell }}</td></tr></tbody>
      </table>
      <p v-if="!totalRows" class="empty-state">这个工作表没有内容。</p>
    </div>
    <div class="workbook-footer"><span>{{ clipped ? '预览前 1000 行、30 列 · 完整内容请下载' : '只读预览 · 公式显示原始表达式' }}</span><div class="workbook-pagination"><button class="text-button" type="button" :disabled="page === 0" @click="page--">上一页</button><span>{{ page + 1 }} / {{ pageCount }}</span><button class="text-button" type="button" :disabled="page + 1 >= pageCount" @click="page++">下一页</button></div></div>
  </div>
</template>
