<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import {
  DialogRoot, DialogPortal, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose,
  DropdownMenuRoot, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
} from 'reka-ui'
import type { CaseRecord, Project } from '../api'

const props = defineProps<{
  projects: Project[]
  cases: CaseRecord[]
  selectedProjectId: string | null
  selectedCaseId: string | null
  canWrite: boolean
  busy: boolean
  error?: string
  taskTitles?: Record<string, string>
  compact?: boolean
}>()
const emit = defineEmits<{
  selectProject: [id: string]
  selectCase: [id: string]
  createProject: [name: string]
  createCase: []
  newTask: []
  close: []
}>()
const projectName = ref('')
const createOpen = ref(false)
const submitted = ref(false)
const query = ref('')
const searchOpen = ref(false)
const searchInput = ref<HTMLInputElement | null>(null)
const searchButton = ref<HTMLButtonElement | null>(null)
const resultList = ref<HTMLElement | null>(null)
const folded = ref(false)
const showArchived = ref(false)
const taskTitle = (item: CaseRecord) => props.taskTitles?.[item.id] || '未命名采购任务'
const visibleCases = computed(() => props.cases.filter(item => showArchived.value || !item.archived_at))
const scopes = [
  { value: 'active', label: '进行中' }, { value: 'all', label: '全部任务' }, { value: 'archived', label: '已归档' },
] as const
const searchScope = ref<(typeof scopes)[number]['value']>('active')
const activeResult = ref(0)
const searchId = useId()
const listId = `${searchId}-results`
let searchReturnFocus: HTMLElement | null = null
const searchPattern = computed(() => {
  const term = query.value.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return term ? new RegExp(`(${term})`, 'iu') : null
})
const searchResults = computed(() => {
  if (!searchOpen.value) return []
  const matches = (title: string) => !searchPattern.value || searchPattern.value.test(title)
  return [
    ...props.cases.filter(item =>
      (searchScope.value === 'all' || Boolean(item.archived_at) === (searchScope.value === 'archived')) && matches(taskTitle(item)),
    ).map(item => ({ kind: 'case' as const, id: item.id, title: taskTitle(item), description: item.archived_at ? '已归档' : '采购任务' })),
    ...props.projects.filter(project => matches(project.name)).map(project => ({
      kind: 'project' as const, id: project.id, title: project.name, description: '工作区',
    })),
  ]
})

watch(() => props.selectedProjectId, () => {
  folded.value = false
  if (submitted.value) { createOpen.value = false; projectName.value = ''; submitted.value = false }
})
watch(searchResults, () => {
  activeResult.value = 0
  resultList.value?.scrollTo?.({ top: 0 })
}, { flush: 'post' })
function selectProject(id: string) {
  if (id === props.selectedProjectId) folded.value = !folded.value
  else { folded.value = false; emit('selectProject', id) }
}
function openSearch() {
  searchReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  query.value = ''
  searchScope.value = 'active'
  activeResult.value = 0
  searchOpen.value = true
}
function restoreSearchFocus() {
  const origin = searchReturnFocus
  searchReturnFocus = null
  if (origin?.isConnected && origin !== document.body && !origin.closest('[inert]')) origin.focus()
  else if (!searchButton.value?.closest('[inert]')) searchButton.value?.focus()
  else document.querySelector<HTMLButtonElement>('.topbar-start .icon-button')?.focus()
}
function selectSearchResult(result: (typeof searchResults.value)[number]) {
  if (props.busy) return
  searchOpen.value = false
  if (result.kind === 'case') {
    folded.value = false
    if (props.cases.find(item => item.id === result.id)?.archived_at) showArchived.value = true
    emit('selectCase', result.id)
  } else {
    if (result.id !== props.selectedProjectId) emit('selectProject', result.id)
    else folded.value = false
    if (props.compact) emit('close')
  }
}
function searchKeydown(event: KeyboardEvent) {
  if (event.isComposing || !searchResults.value.length) return
  const size = searchResults.value.length
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault()
    activeResult.value = (activeResult.value + (event.key === 'ArrowDown' ? 1 : size - 1)) % size
    resultList.value?.children[activeResult.value]?.scrollIntoView?.({ block: 'nearest' })
  } else if (event.key === 'Enter') {
    event.preventDefault()
    const result = searchResults.value[activeResult.value]
    if (result) selectSearchResult(result)
  }
}
function searchShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.repeat ||
      !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'k') return
  if (!searchOpen.value && document.querySelector('dialog[open], [role="dialog"]')) return
  event.preventDefault()
  if (searchOpen.value) searchOpen.value = false
  else openSearch()
}
onMounted(() => window.addEventListener('keydown', searchShortcut))
onUnmounted(() => window.removeEventListener('keydown', searchShortcut))

function submitProject() {
  const name = projectName.value.trim()
  if (!name || props.busy) return
  submitted.value = true
  emit('createProject', name)
}
</script>

<template>
  <aside class="sidebar task-sidebar" aria-label="项目与采购任务">
    <div class="sidebar-brand">
      <span class="sidebar-symbol brand-emblem" aria-hidden="true" /><strong>DocuCheck</strong>
      <button class="sidebar-icon-button" type="button" aria-label="收起采购任务侧栏" title="收起侧栏" @click="emit('close')">
        <svg viewBox="0 0 20 20" aria-hidden="true"><rect x="2.5" y="3.5" width="15" height="13" rx="2" /><path d="M7 4v12m6-9-3 3 3 3" /></svg>
      </button>
    </div>
    <div class="sidebar-shortcuts">
      <button class="sidebar-action" type="button" :disabled="busy || !selectedProjectId || !canWrite" @click="emit('newTask')">
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4v12M4 10h12" /></svg><span>新采购任务</span>
      </button>
      <button ref="searchButton" class="sidebar-action" type="button" :aria-expanded="searchOpen" aria-haspopup="dialog" aria-keyshortcuts="Control+K Meta+K" @click="openSearch">
        <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5" /><path d="m12.3 12.3 4.2 4.2" /></svg><span>搜索任务</span>
        <kbd aria-hidden="true">Ctrl K</kbd>
      </button>
    </div>
    <div class="workspace-heading"><h3>工作区</h3>
      <DropdownMenuRoot>
        <DropdownMenuTrigger class="sidebar-icon-button" aria-label="工作区操作" title="工作区操作" :disabled="busy">
          <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="4" cy="10" r=".9" /><circle cx="10" cy="10" r=".9" /><circle cx="16" cy="10" r=".9" /></svg>
        </DropdownMenuTrigger>
        <DropdownMenuContent class="sidebar-menu" align="end" :side-offset="5">
          <DropdownMenuItem class="sidebar-menu-item" @select="createOpen = true">＋ 新建工作区</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenuRoot>
    </div>
    <div class="workspace-tree">
      <div v-for="project in projects" :key="project.id" class="workspace-group" :class="{ 'workspace-current': project.id === selectedProjectId }">
        <button class="workspace-group-button" type="button" :disabled="busy" :aria-expanded="project.id === selectedProjectId && !folded" :title="project.name" @click="selectProject(project.id)">
          <svg class="workspace-chevron" viewBox="0 0 20 20" aria-hidden="true"><path d="m8 6 4 4-4 4" /></svg>
          <svg class="workspace-folder" viewBox="0 0 20 20" aria-hidden="true"><path d="M2.5 6V4.5h5l2 2h8v9h-15V6Z" /></svg>
          <span>{{ project.name }}</span><small v-if="project.role === 'viewer'">只读</small>
          <small v-if="project.id === selectedProjectId" :aria-label="`${visibleCases.length} 项任务`">{{ visibleCases.length }}</small>
        </button>
        <div v-if="project.id === selectedProjectId && !folded" class="workspace-tasks">
          <nav v-if="visibleCases.length" class="case-list" aria-label="采购任务列表">
            <button v-for="item in visibleCases" :key="item.id" type="button" class="case-item" :class="{ active: item.id === selectedCaseId }"
                    :aria-current="item.id === selectedCaseId ? 'page' : undefined" :title="taskTitle(item)" @click="emit('selectCase', item.id)">
              <span class="task-selection-bar" aria-hidden="true" /><strong>{{ taskTitle(item) }}</strong>
              <svg v-if="item.archived_at" class="task-archive-icon" viewBox="0 0 20 20" role="img" aria-label="已归档"><path d="M4 8h12v9H4zM3 4h14v4H3zM8 11h4" /></svg>
              <time :datetime="item.created_at" :title="new Date(item.created_at).toLocaleString('zh-CN')">{{ new Date(item.created_at).toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' }) }}</time>
            </button>
          </nav>
          <p v-else class="sidebar-hint">还没有采购任务</p>
        </div>
      </div>
      <div v-if="!projects.length" class="sidebar-empty"><p>把相关采购任务放在一个工作区里。</p><button class="sidebar-action" type="button" :disabled="busy" @click="createOpen = true">＋ 创建工作区</button></div>
    </div>
    <label class="sidebar-hint sidebar-archive-toggle"><input v-model="showArchived" type="checkbox" />显示已归档任务</label>
    <div class="sidebar-footer">采购文档核验工作台</div>
    <DialogRoot v-model:open="searchOpen">
      <DialogPortal>
        <DialogOverlay class="sidebar-create-overlay" />
        <DialogContent class="sidebar-create-dialog task-search-dialog"
                       @open-auto-focus.prevent="searchInput?.focus()" @close-auto-focus.prevent="restoreSearchFocus">
          <DialogTitle class="sr-only">搜索任务</DialogTitle>
          <DialogDescription class="sr-only">搜索当前工作区已读取的任务名称，或按名称切换工作区。</DialogDescription>
          <div class="search-input-bar">
            <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5"/><path d="m12.3 12.3 4.2 4.2"/></svg>
            <input ref="searchInput" v-model="query" type="search" role="combobox" aria-label="搜索采购任务或工作区"
                   aria-expanded="true" aria-autocomplete="list" :aria-controls="listId" :aria-activedescendant="searchResults.length ? `${listId}-${activeResult}` : undefined"
                   placeholder="输入任务或工作区名称" @keydown="searchKeydown" />
            <DialogClose class="text-button">关闭</DialogClose>
          </div>
          <div class="search-filter-bar">
            <div class="search-scopes" role="group" aria-label="任务范围">
              <button v-for="scope in scopes" :key="scope.value" type="button" :aria-pressed="searchScope === scope.value"
                      @click="searchScope = scope.value; searchInput?.focus()">{{ scope.label }}</button>
            </div>
            <span role="status">{{ searchResults.length }} 项匹配</span>
          </div>
          <div :id="listId" ref="resultList" class="search-results" role="listbox" aria-label="搜索结果">
            <button v-for="(result, index) in searchResults" :id="`${listId}-${index}`" :key="`${result.kind}-${result.id}`"
                    class="search-result" type="button" role="option" tabindex="-1" :aria-selected="index === activeResult" :disabled="busy"
                    @click="selectSearchResult(result)">
              <span><template v-for="(part, partIndex) in searchPattern ? result.title.split(searchPattern) : [result.title]" :key="partIndex"><mark v-if="partIndex % 2">{{ part }}</mark><template v-else>{{ part }}</template></template></span>
              <small>{{ result.description }}</small>
            </button>
          </div>
          <p v-if="!searchResults.length" class="search-empty">没有找到匹配的任务或工作区</p>
          <footer class="search-footer">↑↓ 切换　Enter 打开　Esc 关闭</footer>
        </DialogContent>
      </DialogPortal>
    </DialogRoot>
    <DialogRoot v-model:open="createOpen">
      <DialogPortal>
      <DialogOverlay class="sidebar-create-overlay" />
      <DialogContent class="sidebar-create-dialog" @interact-outside="busy && $event.preventDefault()" @escape-key-down="busy && $event.preventDefault()">
        <DialogTitle>新建工作区</DialogTitle>
        <DialogDescription>将同一项目的采购任务集中整理。</DialogDescription>
        <form @submit.prevent="submitProject">
          <label for="project-name">工作区名称</label><input id="project-name" v-model="projectName" maxlength="120" placeholder="例如：年度办公采购" :disabled="busy" />
          <p v-if="submitted && error" class="sidebar-create-error" role="alert">{{ error }}</p>
          <div><button type="button" class="button button-secondary" :disabled="busy" @click="createOpen = false">取消</button><button class="button button-primary" type="submit" :disabled="busy || !projectName.trim()">{{ busy ? '创建中…' : '创建工作区' }}</button></div>
        </form>
      </DialogContent>
      </DialogPortal>
    </DialogRoot>
  </aside>
</template>
