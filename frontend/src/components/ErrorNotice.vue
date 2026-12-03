<script setup lang="ts">
import { ref, watch } from 'vue'

const props = defineProps<{ message: string; details?: string }>()
const copyStatus = ref('')
watch(() => [props.message, props.details], () => { copyStatus.value = '' })
async function copy() {
  try {
    await navigator.clipboard.writeText(props.details ?? props.message)
    copyStatus.value = '已复制'
  } catch { copyStatus.value = '未能复制，请选中文字手动复制。' }
}
</script>

<template>
  <div class="error-notice" role="alert">
    <div class="notice-message"><span>{{ message }}</span><div class="notice-actions"><slot /></div></div>
    <details class="notice-details">
      <summary>查看详情</summary>
      <pre>{{ details ?? message }}</pre>
      <button type="button" class="text-button" @click="copy">复制说明</button>
      <span v-if="copyStatus" class="copy-status" role="status">{{ copyStatus }}</span>
    </details>
  </div>
</template>
