<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { accessToken, identity, signOut } from './auth'
import { apiRequest, uploadDocument } from './api'
import type {
  CaseRecord, DocumentRecord, DocumentsResult,
  Project, SnapshotRecord, SnapshotsResult,
} from './api'
import type { ChecklistTarget } from './checklistCandidate'
import CaseSidebar from './components/CaseSidebar.vue'
import CaseActions from './components/CaseActions.vue'
import ProcurementReview from './components/ProcurementReview.vue'
import ErrorNotice from './components/ErrorNotice.vue'
import DocumentsPanel from './components/DocumentsPanel.vue'
import AgentWorkbench from './components/AgentWorkbench.vue'
import ChatWorkspace from './components/ChatWorkspace.vue'
import { Button } from './components/ui/button'
import { DialogRoot, DialogOverlay, DialogContent, DialogTitle, DialogDescription } from 'reka-ui'
const EvidencePanel = defineAsyncComponent(() => import('./components/EvidencePanel.vue'))
const ChecklistPanel = defineAsyncComponent(() => import('./components/ChecklistPanel.vue'))
const ReviewPanel = defineAsyncComponent(() => import('./components/ReviewPanel.vue'))
const MemorySettings = defineAsyncComponent(() => import('./components/MemorySettings.vue'))

const projects = ref<Project[]>([])
const cases = ref<CaseRecord[]>([])
const selectedProjectId = ref<string | null>(null)
const selectedCaseId = ref<string | null>(null)
const handlingOpen = ref(false)
const documents = ref<DocumentsResult | null>(null)
const snapshots = ref<SnapshotRecord[]>([])
const nextSnapshotBefore = ref<number | null>(null)
const loadingOlder = ref(false)
const selectedHistoryId = ref<string | null>(null)
const historyDocuments = ref<DocumentsResult | null>(null)
const historyLoading = ref(false)
const historyError = ref('')
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const page = ref<'checklist' | 'results' | 'history' | null>(null)
const panel = ref<'documents' | 'review' | null>(null)
const documentsVisited = ref(false)
const checklistVisited = ref(false)
const historyVisited = ref(false)
const autoOpenReview = ref(false)
const activeTab = computed(() => page.value ?? (panel.value === 'review' ? 'results' : panel.value ?? 'chat'))
const runsPage = computed(() => page.value === 'results' || page.value === 'history')
const runHistoryId = computed(() => page.value === 'results' ? null : selectedHistoryId.value)
const mobileBreakpoint = 760
const isMobile = ref(window.innerWidth <= mobileBreakpoint)
const sidebarOpen = ref(!isMobile.value)
const sidebarToggle = ref<HTMLButtonElement | null>(null)
const headerTabs = ref<HTMLElement | null>(null)
const workspaceViews = ref<HTMLElement | null>(null)
const tabGeometry = shallowRef<Record<string, { left: number; width: number }>>({})
const currentTabGeometry = computed(() => tabGeometry.value[`tab-${activeTab.value}`])
const topbarScrolled = ref(false)
const scrolledPanes = new WeakMap<HTMLElement, boolean>()
const workspaceScroller = '.chat-scroll, .work-page-body'
let tabsObserver: ResizeObserver | undefined
const motionEnabled = ref(true)
const taskTitles = ref<Record<string, string>>({})
const evidenceTarget = ref<{ caseId: string; snapshotId: string; evidenceId: string } | null>(null)
const documentTarget = ref<{ caseId: string; snapshotId: string; documentId: string } | null>(null)
const originalOpen = computed(() => Boolean(evidenceTarget.value || documentTarget.value))
let evidenceReturnFocus: HTMLElement | null = null
let reportReturnFocus: HTMLElement | null = null
function openEvidence(target: { caseId: string; snapshotId: string; evidenceId: string }) {
  evidenceReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  documentTarget.value = null
  evidenceTarget.value = target
}
function openDocument(target: { caseId: string; snapshotId: string; documentId: string }) {
  if (!originalOpen.value) evidenceReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  evidenceTarget.value = null
  documentTarget.value = target
}
function closeEvidence() {
  evidenceTarget.value = null
  documentTarget.value = null
  void nextTick(() => evidenceReturnFocus?.focus())
}
function focusEvidence() {
  document.querySelector<HTMLElement>('[aria-label="关闭证据面板"]')?.focus()
}
const checklistTarget = ref<ChecklistTarget | null>(null)
const checklistChanges = ref<Record<string, number>>({})
const bindingChanges = ref<Record<string, number>>({})
const reviewTarget = ref<{ caseId: string; snapshotId: string; runId: string } | null>(null)
const pendingReportCorrections = ref<Record<string, { caseId: string; snapshotId: string; count: number }>>({})
const memoryOpen = ref(false)
let refreshTimer: ReturnType<typeof setInterval> | undefined
let selectionVersion = 0
let historyRequestVersion = 0
let historyController: AbortController | null = null
let preparingCase: Promise<string | null> | null = null
let resizeOrigin: { x: number; width: number } | null = null

const checklistSnapshotId = computed(() =>
  checklistTarget.value?.snapshotId ?? documents.value?.snapshot_id ?? snapshots.value[0]?.id ?? null)
const supplierNames = computed(() => Object.fromEntries(
  (documents.value?.documents ?? [])
    .filter((item): item is DocumentRecord & { supplier_handle: string; supplier_name: string } =>
      Boolean(item.supplier_handle && item.supplier_name))
    .map(item => [item.supplier_handle, item.supplier_name])))
function closeMenus(event: MouseEvent) {
  document.querySelectorAll<HTMLDetailsElement>('.account-menu[open], .audit-menu[open]').forEach(menu => {
    if (event.target instanceof Node && !menu.contains(event.target)) menu.open = false
  })
}
function closeSidebar() {
  sidebarOpen.value = false
  sidebarToggle.value?.focus({ preventScroll: true })
}
function chooseSidebarCase(caseId: string) {
  if (isMobile.value && sidebarOpen.value) closeSidebar()
  if (caseId !== selectedCaseId.value) void selectCase(caseId)
}
function updateViewport() {
  const nextMobile = window.innerWidth <= mobileBreakpoint
  if (nextMobile && !isMobile.value) {
    if (document.activeElement?.closest('.task-sidebar')) closeSidebar()
    else sidebarOpen.value = false
  }
  isMobile.value = nextMobile
}
function observeTabs() {
  const nav = headerTabs.value
  if (!nav || typeof ResizeObserver === 'undefined') return
  const tabs = [...nav.querySelectorAll<HTMLButtonElement>('button[data-test]')]
  // Measure after layout. Changing tabs only reads these cached positions.
  tabsObserver = new ResizeObserver(() => {
    const origin = nav.getBoundingClientRect().left + nav.clientLeft - nav.scrollLeft
    tabGeometry.value = Object.fromEntries(tabs.map(tab => {
      const rect = tab.getBoundingClientRect()
      return [tab.dataset.test!, { left: rect.left - origin, width: rect.width }]
    }))
  })
  tabsObserver.observe(nav, { box: 'border-box' })
  tabs.forEach(tab => tabsObserver?.observe(tab, { box: 'border-box' }))
}
function workspaceScrolled(event: Event) {
  const scroller = event.target
  if (!(scroller instanceof HTMLElement) || !scroller.matches(workspaceScroller)) return
  const scrolled = scroller.scrollTop > 6
  scrolledPanes.set(scroller, scrolled)
  if (scroller.closest('.workspace-pane:not([inert])')) topbarScrolled.value = scrolled
}
watch([page, panel], () => {
  const pane = workspaceViews.value?.querySelector('.workspace-pane:not([inert])')
  const scroller = pane?.querySelector<HTMLElement>(workspaceScroller)
  topbarScrolled.value = scroller ? (scrolledPanes.get(scroller) ?? false) : false
}, { flush: 'post' })
function workspaceKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented || document.querySelector('dialog[open], [role="dialog"]')) return
  const menu = document.querySelector<HTMLDetailsElement>('.account-menu[open], .audit-menu[open]')
  if (menu) { menu.open = false; menu.querySelector('summary')?.focus(); event.preventDefault(); return }
  if (event.target instanceof HTMLElement && event.target.closest('input, textarea, select, [contenteditable="true"]')) return
  if (evidenceTarget.value) closeEvidence()
  else if (sidebarOpen.value && isMobile.value) closeSidebar()
}

function newTask() {
  ++selectionVersion
  cancelHistoryLoad()
  documentsVisited.value = false; checklistVisited.value = false; historyVisited.value = false
  selectedCaseId.value = null; documents.value = null; snapshots.value = []
  nextSnapshotBefore.value = null; selectedHistoryId.value = null; historyDocuments.value = null
  evidenceTarget.value = null; panel.value = null; page.value = null; error.value = ''
  checklistTarget.value = null; reviewTarget.value = null
}

async function prepareCase(): Promise<string | null> {
  if (selectedCaseId.value) return selectedCaseId.value
  if (preparingCase) return preparingCase
  const projectId = selectedProjectId.value
  const version = selectionVersion
  if (!projectId || !canWrite.value || busy.value) return null
  preparingCase = (async () => {
    busy.value = true
    try {
      const created = await apiRequest<CaseRecord>('/cases', accessToken, { method: 'POST', body: JSON.stringify({ project_id: projectId }) })
      if (version !== selectionVersion) return null
      cases.value = [created, ...cases.value]
      await selectCase(created.id)
      return selectedCaseId.value === created.id && selectionVersion === version + 1 ? created.id : null
    } catch (reason) { if (version === selectionVersion) error.value = friendlyError(reason); return null }
    finally { busy.value = false; preparingCase = null }
  })()
  return preparingCase
}

async function openDocuments() {
  if (!selectedCaseId.value && !await prepareCase()) return
  page.value = null
  panel.value = 'documents'; evidenceTarget.value = null
  documentsVisited.value = true
}

function openChat() {
  page.value = null; panel.value = null; evidenceTarget.value = null
}
function openResults() {
  if (!selectedCaseId.value || (page.value === 'results' && panel.value === 'review')) return
  autoOpenReview.value = true
  panel.value = null
  page.value = 'results'
  historyVisited.value = true
  evidenceTarget.value = null
}

function openChecklistPanel() {
  if (!selectedCaseId.value || !checklistSnapshotId.value) return
  if (!checklistVisited.value || checklistTarget.value?.readOnly) checklistTarget.value = null
  checklistVisited.value = true
  panel.value = null
  page.value = 'checklist'
  evidenceTarget.value = null
}

function openChecklistFromChat(target: ChecklistTarget) {
  if (target.caseId !== selectedCaseId.value) return
  checklistTarget.value = target
  checklistVisited.value = true
  panel.value = null
  page.value = 'checklist'
  evidenceTarget.value = null
}

function openHistory() {
  if (!selectedCaseId.value) return
  autoOpenReview.value = false
  panel.value = null
  page.value = 'history'
  historyVisited.value = true
  evidenceTarget.value = null
}

function closePage() {
  page.value = null
}

function closeReport() {
  autoOpenReview.value = false
  panel.value = null
  void nextTick(() => reportReturnFocus?.focus())
}

function checklistChanged(target: { caseId: string; snapshotId: string }) {
  if (target.caseId !== selectedCaseId.value) return
  checklistChanges.value = { ...checklistChanges.value,
    [target.snapshotId]: (checklistChanges.value[target.snapshotId] ?? 0) + 1 }
}
function bindingsChanged(target: { caseId: string; snapshotId: string }) {
  if (target.caseId !== selectedCaseId.value || target.snapshotId !== documents.value?.snapshot_id) return
  bindingChanges.value = { ...bindingChanges.value,
    [target.snapshotId]: (bindingChanges.value[target.snapshotId] ?? 0) + 1 }
}

function openReviewFromChat(target: { caseId: string; snapshotId: string; runId: string }) {
  if (target.caseId !== selectedCaseId.value) return
  reportReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  // A report opened while editing the checklist returns to the chat; history keeps its page behind the panel.
  if (page.value === 'checklist') page.value = null
  reviewTarget.value = target
  panel.value = 'review'; evidenceTarget.value = null
}

function trackReportCorrection(target: { caseId: string; snapshotId: string; runId: string }, completion: Promise<unknown>) {
  if (target.caseId !== selectedCaseId.value || target.runId !== reviewTarget.value?.runId
    || target.snapshotId !== reviewTarget.value?.snapshotId) return
  pendingReportCorrections.value = { ...pendingReportCorrections.value, [target.runId]: {
    ...target, count: (pendingReportCorrections.value[target.runId]?.count ?? 0) + 1,
  } }
  const reload = () => {
    const next = { ...pendingReportCorrections.value }
    const record = next[target.runId]
    if (!record) return
    next[target.runId] = { ...record, count: Math.max(0, record.count - 1) }
    // Keep completed entries: a fast start/end may be batched into one child update.
    pendingReportCorrections.value = next
  }
  void completion.then(reload, reload)
}

const selectedCase = computed(() => cases.value.find(
  item => item.id === selectedCaseId.value,
) ?? null)
const selectedProject = computed(() => projects.value.find(
  item => item.id === selectedProjectId.value,
) ?? null)
const projectCanWrite = computed(() => selectedProject.value?.role === 'owner' ||
  selectedProject.value?.role === 'editor')
const canWrite = computed(() => projectCanWrite.value && !selectedCase.value?.archived_at)
const displayName = computed(() => String(
  identity.tokenParsed?.preferred_username || identity.tokenParsed?.name || '已登录用户',
))

function friendlyError(reason: unknown): string {
  const code = reason instanceof Error ? reason.message : 'request_failed'
  return ({
    not_found: '没有找到该资源，或当前账号无权访问。',
    revision_conflict: '资料已更新，请刷新后重试。',
    invalid_supplier_binding: '供应商标识或名称与已有资料不一致。',
    file_limit: '文件超过上传大小限制。',
    invalid_file: '无法读取该文件，请确认是有效的 PDF 或 XLSX。',
    unsupported_file: '仅支持 PDF 和 XLSX。',
    session_expired: '登录已过期，请重新登录。',
    case_archived: '任务已归档，请重新开启后继续处理。',
  } as Record<string, string>)[code] ?? `操作未完成（${code}）。`
}

async function loadProjects() {
  const response = await apiRequest<{ projects: Project[] }>('/projects', accessToken)
  projects.value = response.projects
  const nextId = projects.value.some(item => item.id === selectedProjectId.value)
    ? selectedProjectId.value : projects.value[0]?.id ?? null
  if (nextId) await selectProject(nextId)
  else {
    cancelHistoryLoad()
    selectedProjectId.value = null
    selectedCaseId.value = null
    cases.value = []
    documents.value = null
    snapshots.value = []
    nextSnapshotBefore.value = null
    loadingOlder.value = false
    selectedHistoryId.value = null
    historyDocuments.value = null
    page.value = null
    panel.value = null
  }
}

async function selectProject(projectId: string) {
  const version = ++selectionVersion
  cancelHistoryLoad()
  selectedProjectId.value = projectId
  selectedCaseId.value = null
  cases.value = []
  documents.value = null
  snapshots.value = []
  nextSnapshotBefore.value = null
  loadingOlder.value = false
  selectedHistoryId.value = null
  historyDocuments.value = null
  error.value = ''
  evidenceTarget.value = null
  panel.value = null
  page.value = null
  checklistTarget.value = null; reviewTarget.value = null
  try {
    const response = await apiRequest<{ cases: CaseRecord[] }>(
      `/projects/${projectId}/cases`, accessToken,
    )
    if (version !== selectionVersion) return
    cases.value = response.cases
    if (cases.value.length) await selectCase(cases.value[0].id)
  } catch (reason) {
    if (version === selectionVersion) error.value = friendlyError(reason)
  }
}

async function openHandling() {
  autoOpenReview.value = false; handlingOpen.value = false
  await selectHistory(null)
  openHistory()
  await nextTick(); handlingOpen.value = true
}
async function refreshCaseState() {
  const id = selectedCaseId.value, project = selectedProjectId.value
  if (!id || !project) return
  const response = await apiRequest<{ cases: CaseRecord[] }>(`/projects/${project}/cases`, accessToken)
  if (project === selectedProjectId.value) cases.value = response.cases
}
function taskDeleted(caseId: string) {
  cases.value = cases.value.filter(item => item.id !== caseId)
  if (selectedCaseId.value === caseId) newTask()
}

async function selectCase(caseId: string) {
  const version = ++selectionVersion
  const switchingCase = selectedCaseId.value !== caseId
  handlingOpen.value = false
  cancelHistoryLoad()
  if (switchingCase) {
    documentsVisited.value = panel.value === 'documents'; checklistVisited.value = false; historyVisited.value = false
    page.value = null
    // The documents panel follows the new Case; a report belongs to the old one and must close.
    if (panel.value === 'review') {
      panel.value = null
    }
  }
  selectedCaseId.value = caseId
  documents.value = null
  snapshots.value = []
  nextSnapshotBefore.value = null
  loadingOlder.value = false
  selectedHistoryId.value = null
  historyDocuments.value = null
  error.value = ''
  evidenceTarget.value = null
  checklistTarget.value = null; reviewTarget.value = null
  try {
    const [current, history] = await Promise.all([
      apiRequest<DocumentsResult>(`/cases/${caseId}/documents`, accessToken),
      apiRequest<SnapshotsResult>(`/cases/${caseId}/snapshots`, accessToken),
    ])
    if (version === selectionVersion) {
      documents.value = current
      cases.value = cases.value.map(item => item.id === caseId
        ? { ...item, revision: current.revision } : item)
      snapshots.value = history.snapshots
      nextSnapshotBefore.value = history.next_before_revision
    }
  } catch (reason) {
    if (version === selectionVersion) error.value = friendlyError(reason)
  }
}

async function refreshAfterCorrection(target: { caseId: string; fromSnapshotId: string }) {
  const { caseId, fromSnapshotId } = target
  if (selectedCaseId.value !== caseId) return
  const version = selectionVersion + 1
  await selectCase(caseId)
  if (selectedCaseId.value !== caseId || version !== selectionVersion) return
  await selectHistory(fromSnapshotId)
  panel.value = null
  page.value = 'history'
  evidenceTarget.value = null
}

function cancelHistoryLoad() {
  ++historyRequestVersion
  historyController?.abort()
  historyController = null
  historyDocuments.value = null
  historyLoading.value = false
  historyError.value = ''
}

async function selectHistory(snapshotId: string | null) {
  const caseId = selectedCaseId.value
  cancelHistoryLoad()
  evidenceTarget.value = null
  selectedHistoryId.value = snapshotId
  if (!caseId || !snapshotId) return
  const version = selectionVersion
  const requestVersion = historyRequestVersion
  const controller = new AbortController()
  historyController = controller
  historyLoading.value = true
  const isCurrent = () => version === selectionVersion && requestVersion === historyRequestVersion
  let timedOut = false
  let rejectInterrupted!: (reason: Error) => void
  const interrupted = new Promise<never>((_resolve, reject) => { rejectInterrupted = reject })
  const abort = () => rejectInterrupted(new Error(timedOut ? 'history_timeout' : 'history_cancelled'))
  controller.signal.addEventListener('abort', abort, { once: true })
  // Bound the UI wait as well as fetch, including a token provider that never settles.
  const timeout = setTimeout(() => { timedOut = true; controller.abort() }, 20_000)
  try {
    const result = await Promise.race([
      apiRequest<DocumentsResult>(`/cases/${caseId}/snapshots/${snapshotId}/documents`, accessToken,
        { signal: controller.signal }),
      interrupted,
    ])
    if (isCurrent()) {
      if (result.case_id !== caseId || result.snapshot_id !== snapshotId) throw new Error('history_scope')
      historyDocuments.value = result
    }
  } catch (reason) {
    if (isCurrent()) {
      const code = reason instanceof Error ? reason.message : ''
      historyError.value = ({
        history_timeout: '历史资料读取超时，请重试或返回当前版本。',
        not_found: '该历史资料不存在，或当前账号无权访问。',
        session_expired: '登录已过期，请重新登录后重试历史资料。',
      } as Record<string, string>)[code] ?? '历史资料加载失败，请重试或返回当前版本。'
    }
  } finally {
    clearTimeout(timeout)
    controller.signal.removeEventListener('abort', abort)
    if (isCurrent()) {
      historyLoading.value = false
      historyController = null
    }
  }
}

async function loadOlderSnapshots() {
  const caseId = selectedCaseId.value
  const before = nextSnapshotBefore.value
  if (!caseId || before === null || loadingOlder.value) return
  const version = selectionVersion
  loadingOlder.value = true
  try {
    const result = await apiRequest<SnapshotsResult>(
      `/cases/${caseId}/snapshots?before_revision=${before}`, accessToken,
    )
    if (version === selectionVersion && before === nextSnapshotBefore.value) {
      snapshots.value.push(...result.snapshots)
      nextSnapshotBefore.value = result.next_before_revision
    }
  } catch (reason) {
    if (version === selectionVersion) error.value = friendlyError(reason)
  } finally {
    if (version === selectionVersion) loadingOlder.value = false
  }
}

async function createProject(name: string) {
  if (busy.value) return
  const version = selectionVersion
  busy.value = true
  error.value = ''
  try {
    const created = await apiRequest<Project>('/projects', accessToken, {
      method: 'POST', body: JSON.stringify({ name }),
    })
    const response = await apiRequest<{ projects: Project[] }>('/projects', accessToken)
    if (version !== selectionVersion) return
    projects.value = response.projects
    await selectProject(created.id)
  } catch (reason) {
    if (version === selectionVersion) error.value = friendlyError(reason)
  } finally {
    busy.value = false
  }
}

async function createCase() {
  const projectId = selectedProjectId.value
  const version = selectionVersion
  if (!projectId || !projectCanWrite.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const created = await apiRequest<CaseRecord>('/cases', accessToken, {
      method: 'POST',
      body: JSON.stringify({ project_id: projectId }),
    })
    if (version !== selectionVersion) return
    const response = await apiRequest<{ cases: CaseRecord[] }>(
      `/projects/${projectId}/cases`, accessToken,
    )
    if (version !== selectionVersion) return
    cases.value = response.cases
    await selectCase(created.id)
  } catch (reason) {
    if (version === selectionVersion) error.value = friendlyError(reason)
  } finally {
    busy.value = false
  }
}

async function handleUpload(payload: {
  file: File
  role: DocumentRecord['role']
  supplierHandle: string
  supplierName: string
  modelName: string
  uploadMode: 'append' | 'replace'
  replaceDocumentId: string
}) {
  const caseId = selectedCaseId.value
  const projectId = selectedProjectId.value
  const version = selectionVersion
  const revision = documents.value?.revision
  if (!caseId || !projectId || revision === undefined || !canWrite.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await uploadDocument(caseId, payload.file, payload.role,
                         payload.supplierHandle, payload.supplierName,
                         revision, accessToken,
                         payload.modelName, { mode: payload.uploadMode, documentId: payload.replaceDocumentId || undefined })
    if (version !== selectionVersion) return
    const response = await apiRequest<{ cases: CaseRecord[] }>(
      `/projects/${projectId}/cases`, accessToken,
    )
    if (version !== selectionVersion) return
    cases.value = response.cases
    await selectCase(caseId)
  } catch (reason) {
    if (version === selectionVersion) error.value = friendlyError(reason)
  } finally {
    busy.value = false
  }
}

async function refreshDocuments(force = false) {
  const caseId = selectedCaseId.value
  const version = selectionVersion
  if (!caseId || busy.value) return
  if (force && selectedHistoryId.value) {
    await selectHistory(selectedHistoryId.value)
    return
  }
  if (!force && !documents.value?.documents.some(item =>
    item.parse_status === 'pending' || item.parse_status === 'processing')) return
  try {
    const response = await apiRequest<DocumentsResult>(
      `/cases/${caseId}/documents`, accessToken,
    )
    if (caseId === selectedCaseId.value && version === selectionVersion &&
        (!documents.value || response.revision >= documents.value.revision)) {
      documents.value = response
    }
  } catch (reason) {
    if (version === selectionVersion) error.value = friendlyError(reason)
  }
}

onMounted(async () => {
  window.addEventListener('resize', updateViewport)
  observeTabs()
  try {
    await loadProjects()
  } catch (reason) {
    error.value = friendlyError(reason)
  } finally {
    loading.value = false
  }
  refreshTimer = setInterval(() => { void refreshDocuments() }, 4000)
})

onUnmounted(() => {
  window.removeEventListener('resize', updateViewport)
  tabsObserver?.disconnect()
  cancelHistoryLoad()
  if (refreshTimer) clearInterval(refreshTimer)
})
</script>

<template>
  <div class="chat-app" :data-motion="motionEnabled ? 'on' : 'off'" :class="{ 'sidebar-collapsed': !sidebarOpen }" @click="closeMenus" @keydown="workspaceKeydown">
    <div v-if="sidebarOpen" class="sidebar-scrim" @click="closeSidebar" />
    <CaseSidebar :inert="!sidebarOpen || undefined" :compact="isMobile" :projects="projects" :cases="cases" :task-titles="taskTitles"
                 :selected-project-id="selectedProjectId" :selected-case-id="selectedCaseId"
                 :can-write="projectCanWrite" :busy="busy || loading" :error="error"
                 @select-project="selectProject" @select-case="chooseSidebarCase"
                 @create-project="createProject" @create-case="createCase" @new-task="newTask" @close="closeSidebar" />
    <main class="chat-main">
      <div v-if="error" class="alert chat-global-alert" role="alert"><span>{{ error }}</span><button class="text-button" @click="error = ''">关闭</button></div>
        <header class="chat-topbar" :class="{ 'is-scrolled': topbarScrolled }">
          <div class="topbar-start">
            <button ref="sidebarToggle" class="icon-button" aria-label="切换采购任务侧栏" :aria-expanded="sidebarOpen" @click="sidebarOpen = !sidebarOpen">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/></svg>
            </button>
            <div class="chat-page-title"><strong>{{ selectedCase ? taskTitles[selectedCase.id] ?? '采购任务' : '新采购任务' }}</strong><span>{{ selectedProject?.name ?? '创建一个工作区，开始采购对话' }}</span></div>
          </div>
          <nav ref="headerTabs" class="chat-header-tools" :class="{ 'has-tab-indicator': currentTabGeometry }" aria-label="采购工作区">
            <span v-if="currentTabGeometry" class="tab-indicator" aria-hidden="true"
                  :style="{ width: `${currentTabGeometry.width}px`, transform: `translateX(${currentTabGeometry.left}px)` }" />
            <Button variant="ghost" class="text-button" data-test="tab-chat" :aria-current="activeTab === 'chat' ? 'page' : undefined" @click="openChat">对话</Button>
            <Button variant="ghost" class="text-button" data-test="tab-documents" :disabled="!selectedProjectId || busy" :aria-current="activeTab === 'documents' ? 'page' : undefined" @click="openDocuments">资料<span v-if="documents?.documents.length" class="file-count">{{ documents.documents.length }}</span></Button>
            <Button variant="ghost" class="text-button" data-test="tab-checklist" :disabled="!selectedCaseId || !checklistSnapshotId" :aria-current="activeTab === 'checklist' ? 'page' : undefined" @click="openChecklistPanel">审查清单</Button>
            <Button variant="ghost" class="text-button" data-test="tab-results" :disabled="!selectedCaseId" :aria-current="activeTab === 'results' ? 'page' : undefined" @click="openResults">核验结果</Button>
            <Button variant="ghost" class="text-button" data-test="tab-history" :disabled="!selectedCaseId" :aria-current="activeTab === 'history' ? 'page' : undefined" @click="openHistory">历史核验</Button>
          </nav>
          <details class="account-menu"><summary :aria-label="`${displayName}的账号菜单`">{{ displayName.slice(0, 1).toUpperCase() }}</summary><div><strong>{{ displayName }}</strong><label class="motion-toggle" title="系统减少动效设置优先；本页有效"><input v-model="motionEnabled" type="checkbox" />柔和动效</label><button class="text-button" @click="memoryOpen = true">记忆偏好</button><button class="text-button" @click="signOut">退出登录</button></div></details>
        </header>
      <CaseActions v-if="selectedCase" :task="selectedCase" :revision="documents?.revision ?? selectedCase.revision" :can-write="projectCanWrite" :can-delete="selectedProject?.role === 'owner'" :busy="busy || loading"
                   @handling="openHandling" @changed="refreshCaseState" @deleted="taskDeleted" />
      <div ref="workspaceViews" class="workspace-views" @scroll.capture.passive="workspaceScrolled">
      <div v-show="!page && !panel" class="chat-view workspace-pane" :inert="Boolean(page || panel) || undefined">

        <div v-if="loading" class="loading-state" role="status">正在读取工作区…</div>
        <ChatWorkspace v-else :case-id="selectedCaseId" :scope-key="selectedProjectId ?? ''" :revision="documents?.revision ?? selectedCase?.revision ?? 0" :pending-report-corrections="pendingReportCorrections"
                       :checklist-changes="checklistChanges" :binding-changes="bindingChanges"
                       :can-write="canWrite" :busy="busy" :prepare-case="prepareCase"
                       @upload="openDocuments" @title="taskTitles[$event.caseId] = $event.title"
                       @open-evidence="openEvidence"
                       @manage-checklist="openChecklistPanel"
                       @open-checklist="openChecklistFromChat" @open-review="openReviewFromChat" />
      </div>
      <section v-if="documentsVisited" v-show="panel === 'documents' && !page" :inert="(panel !== 'documents' || Boolean(page)) || undefined" class="work-page workspace-pane" aria-label="采购资料页面">
        <div class="work-page-body"><div class="work-page-inner documents-inner">
          <DocumentsPanel :selected-case="selectedCase" :documents="documents"
                          :snapshots="snapshots" :next-snapshot-before="nextSnapshotBefore" :loading-older="loadingOlder"
                          :selected-history-id="selectedHistoryId" :history-documents="historyDocuments" :can-write="canWrite" :busy="busy"
                          :history-loading="historyLoading" :history-error="historyError"
                          :refresh-key="checklistChanges[documents?.snapshot_id ?? ''] ?? 0"
                          :binding-refresh-key="bindingChanges[documents?.snapshot_id ?? ''] ?? 0" :notify-bindings-confirmed="bindingsChanged"
                          @upload="handleUpload" @open-document="openDocument" @select-history="selectHistory" @load-older-snapshots="loadOlderSnapshots" @refresh-documents="refreshDocuments(true)" />
        </div></div>
      </section>
      <section v-if="checklistVisited" v-show="page === 'checklist' && panel !== 'review'" :inert="(page !== 'checklist' || panel === 'review') || undefined" class="work-page workspace-pane" aria-label="审查清单">
        <header class="work-page-top">
          <button type="button" class="work-page-back" aria-label="返回对话" @click="closePage">← 返回对话</button>
          <div class="work-page-heading"><h1>审查清单</h1><span>本次采购需要核对的要求</span></div>
        </header>
        <div class="work-page-body"><div class="work-page-inner">
          <ChecklistPanel v-if="checklistSnapshotId" :key="(selectedCaseId ?? '') + ':' + checklistSnapshotId"
                          :case-id="selectedCaseId!" :snapshot-id="checklistSnapshotId"
                          :revision="documents?.revision ?? 0" :can-write="canWrite && !busy"
                          :candidate="checklistTarget?.candidate ?? null" :candidate-read-only="checklistTarget?.readOnly ?? false"
                          @saved="checklistChanged" @confirmed="checklistChanged" @open-evidence="openEvidence" />
          <p v-else class="state-note">请先上传资料，再编辑审查清单。</p>
        </div></div>
      </section>
      <section v-if="historyVisited" v-show="runsPage && panel !== 'review'" :inert="(!runsPage || panel === 'review') || undefined" class="work-page workspace-pane" :aria-label="page === 'results' ? '核验结果' : '历史核验'">
        <header class="work-page-top">
          <button type="button" class="work-page-back" aria-label="返回对话" @click="closePage">← 返回对话</button>
          <div class="work-page-heading"><h1>{{ page === 'results' ? '核验结果' : '历史核验' }}</h1><span>{{ page === 'results' ? '当前资料版本的核验与处理记录' : '按资料版本回看分析与核验记录' }}</span></div>
        </header>
        <div class="work-page-body"><div class="work-page-inner history-inner">
          <ProcurementReview v-if="selectedCaseId && !runHistoryId" :key="selectedCaseId" :case-id="selectedCaseId" :revision="documents?.revision ?? selectedCase?.revision ?? 0"
                             :documents="documents" :can-write="canWrite" :open="handlingOpen" :refresh-key="checklistChanges[documents?.snapshot_id ?? ''] ?? 0" @open-evidence="openEvidence" />
          <label v-if="page === 'history' && snapshots.length" class="workspace-history">查看资料版本<select class="field-control" :value="selectedHistoryId ?? ''" @change="selectHistory(($event.target as HTMLSelectElement).value || null)"><option value="">当前版本 {{ documents?.revision ?? 0 }}</option><option v-for="snapshot in snapshots.filter(item => item.revision !== documents?.revision)" :key="snapshot.id" :value="snapshot.id">历史版本 {{ snapshot.revision }}</option></select></label>
          <div v-if="runHistoryId && historyLoading" class="loading-state" role="status">正在读取历史资料…</div>
          <ErrorNotice v-else-if="runHistoryId && historyError" :message="historyError">
            <button class="text-button" type="button" :disabled="busy" @click="refreshDocuments(true)">重试</button>
            <button class="text-button" type="button" @click="selectHistory(null)">返回当前版本</button>
          </ErrorNotice>
          <AgentWorkbench v-else :case-id="selectedCaseId" :documents="documents" :history-documents="historyDocuments" :selected-history-id="runHistoryId" :can-write="canWrite" history-only
                          :auto-open-report="autoOpenReview && page === 'results' && panel !== 'review'"
                          @open-evidence="openEvidence" @open-review="openReviewFromChat" @changed="refreshAfterCorrection" />
        </div></div>
      </section>
      <section v-if="reviewTarget" v-show="panel === 'review'" :inert="(panel !== 'review') || undefined" class="work-page report-page workspace-pane" aria-label="核验结果页面">
        <header class="work-page-top">
          <button type="button" class="work-page-back" aria-label="关闭审查报告" @click="closeReport(); evidenceTarget = null">
            <span aria-hidden="true">←</span> {{ page === 'history' ? '返回历史核验' : page === 'results' ? '返回核验结果' : '返回对话' }}
          </button>
          <div class="work-page-heading"><h1>审查报告</h1><span>逐项核对结果与原文依据</span></div>
        </header>
        <div class="work-page-body"><div class="work-page-inner report-inner">
          <ReviewPanel :case-id="reviewTarget.caseId" :run-id="reviewTarget.runId" :snapshot-id="reviewTarget.snapshotId"
                       :revision="documents?.revision ?? 0" :can-write="canWrite && !busy" :supplier-names="supplierNames"
                       @open-evidence="openEvidence" @correction-submitted="trackReportCorrection" />
        </div></div>
      </section>
      </div>
    </main>

    <DialogRoot :open="originalOpen" @update:open="!$event && closeEvidence()">
      <DialogOverlay class="original-overlay" />
      <DialogContent class="original-modal evidence-modal-panel" @close-auto-focus.prevent>
        <DialogTitle class="sr-only">{{ evidenceTarget ? '查看引用原文' : '查看文件' }}</DialogTitle>
        <DialogDescription class="sr-only">在这里阅读已上传的原始文件，或下载到本地查看。</DialogDescription>
        <EvidencePanel v-if="originalOpen" :target="evidenceTarget" :document-target="documentTarget" :width="960" @close="closeEvidence" @settled="focusEvidence" @open-document="openDocument" />
      </DialogContent>
    </DialogRoot>
    <MemorySettings v-if="memoryOpen" @close="memoryOpen = false" />
  </div>
</template>
