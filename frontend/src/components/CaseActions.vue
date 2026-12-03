<script setup lang="ts">
import { ref, watch } from 'vue'
import { DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
import { apiRequest } from '../api'
import { accessToken } from '../auth'
import type { CaseRecord } from '../api'

const props = defineProps<{ task: CaseRecord; revision: number; canWrite: boolean; canDelete: boolean; busy: boolean }>()
const emit = defineEmits<{ changed: []; deleted: [caseId: string]; handling: [] }>()
const action = ref<'archive' | 'delete' | null>(null)
const reason = ref('')
const saving = ref(false)
const error = ref('')
watch(() => props.task.id, () => { action.value = null; reason.value = ''; error.value = '' })
async function submit() {
  if (saving.value || !action.value || (action.value === 'archive' && !reason.value.trim())) return
  const id = props.task.id
  saving.value = true; error.value = ''
  try {
    if (action.value === 'delete') {
      await apiRequest(`/cases/${id}?expected_revision=${props.task.revision}`, accessToken, { method: 'DELETE' })
      if (id === props.task.id) emit('deleted', id)
    } else {
      await apiRequest(`/cases/${id}/archive`, accessToken, { method: 'PUT', body: JSON.stringify({
        expected_revision: props.task.revision, archived: !props.task.archived_at, reason: reason.value.trim(),
      }) })
      if (id === props.task.id) emit('changed')
    }
    if (id === props.task.id) { action.value = null; reason.value = '' }
  } catch (e) {
    if (id === props.task.id) error.value = e instanceof Error && e.message === 'case_busy'
      ? '任务仍在执行，请等待处理结束后归档。' : '操作未完成，请刷新任务后重试。'
  } finally { saving.value = false }
}
</script>

<template>
  <div class="case-actions">
    <div class="case-actions-meta">
      <span>资料版本 {{ revision }}</span>
      <span v-if="task.archived_at" :title="task.archive_reason ?? ''">已归档 · 只读</span>
    </div>
    <div class="case-actions-links">
      <button class="text-button" :disabled="busy" @click="emit('handling')">处理意见</button>
      <button v-if="canWrite" class="text-button" :disabled="busy" @click="action = 'archive'; error = ''">{{ task.archived_at ? '重新开启' : '完成并归档' }}</button>
      <button v-if="canDelete" class="text-button" :disabled="busy" @click="action = 'delete'; error = ''">删除任务</button>
    </div>
    <DialogRoot :open="action !== null" @update:open="!$event && !saving && (action = null)">
      <DialogPortal><DialogOverlay class="confirm-overlay" />
        <DialogContent class="confirm-card" @escape-key-down="saving && $event.preventDefault()" @interact-outside="saving && $event.preventDefault()">
          <DialogTitle>{{ action === 'delete' ? '删除整个采购任务' : task.archived_at ? '重新开启任务' : '完成并归档任务' }}</DialogTitle>
          <DialogDescription>{{ action === 'delete'
            ? '将清理本任务的资料、对话、审查结果和人工处理记录。其他任务仍在使用的原件会保留。此操作无法从界面撤销，请先导出需要保留的记录。'
            : task.archived_at ? '重新开启后可以继续补充资料和复审，旧记录保留。'
            : '归档后保留资料、报告和处理意见，只能查看和导出；可以明确重新开启。仍未解决的问题也会保留。' }}</DialogDescription>
          <label v-if="action === 'archive'">{{ task.archived_at ? '重新开启理由' : '本次评审结束说明' }}<textarea v-model="reason" class="field-control" maxlength="2000" :disabled="saving" /></label>
          <p v-if="error" role="alert">{{ error }}</p>
          <div class="confirm-actions"><button class="button button-secondary" :disabled="saving" @click="action = null">取消</button>
            <button class="button button-primary" :disabled="saving || (action === 'archive' && !reason.trim())" @click="submit">{{ saving ? '正在处理…' : '确认' }}</button></div>
        </DialogContent>
      </DialogPortal>
    </DialogRoot>
  </div>
</template>

<style scoped>
.case-actions { display: flex; gap: 8px 16px; flex-wrap: wrap; justify-content: space-between; align-items: center; padding: 6px 24px; border-bottom: 1px solid rgba(24, 33, 48, .055); }
.case-actions-meta, .case-actions-links { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; color: var(--ink-muted); font-size: var(--text-sm); }
.case-actions-links .text-button { padding-inline: 0; font-weight: 500; }
.confirm-card label { display: grid; gap: 8px; margin-top: 16px; }.confirm-card textarea { min-height: 90px; }.confirm-actions { display: flex; justify-content: flex-end; gap: 12px; margin-top: 20px; }
@media (max-width: 760px) {
  .case-actions { padding: 8px 14px 3px; gap: 0 12px; }
  .case-actions-links { gap: 0 12px; }
  .case-actions-links .text-button { min-height: 36px; }
}
</style>
