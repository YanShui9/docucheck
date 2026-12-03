// @vitest-environment jsdom
import { afterEach, expect, test, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ReviewPreparation from './ReviewPreparation.vue'

const { apiRequest } = vi.hoisted(() => ({ apiRequest: vi.fn() }))
vi.mock('../api', () => ({ apiRequest }))
vi.mock('../auth', () => ({ accessToken: async () => 'token' }))
const wrappers: ReturnType<typeof mount>[] = []
afterEach(() => { wrappers.splice(0).forEach(w => w.unmount()); apiRequest.mockReset() })
function data() {
  return {
    documents: { case_id: 'case', revision: 1, snapshot_id: 'snap', documents: [
      { id: 'quote', original_name: '供应商报价.xlsx', role: 'quote', supplier_name: '供应商A', parse_status: 'complete' }] },
    checklist: { case_id: 'case', snapshot_id: 'snap', revision: 1, is_current_snapshot: true, execution_available: true,
      confirmed_version: { id: 'check-1', definition: { items: [{ item_id: 'chair', name: '办公椅' }], criteria: [
        { criterion_id: 'price', item_id: 'chair', name: '价格', enabled: true, required: false, conditions: ['含运费时适用'], rule: { type: 'money', operator: 'lte', value: '360', tax_basis: 'included', currency: 'CNY', per_unit: '把' } }] } } },
    bindings: { case_id: 'case', snapshot_id: 'snap', state: 'confirmed', current_version: { id: 'binding-1', checklist_version_id: 'check-1', payload: { entries: [{ document_id: 'quote', item_id: 'chair', selector: { kind: 'whole' } }] } } },
  }
}
function setup(state = data()) {
  apiRequest.mockImplementation((path: string) => Promise.resolve(path.endsWith('/documents') ? state.documents : path.endsWith('/checklist') ? state.checklist : state.bindings))
  const w = mount(ReviewPreparation, { props: { caseId: 'case', revision: 1, canWrite: true },
    global: { stubs: { DialogPortal: { template: '<slot />' } } } })
  wrappers.push(w); return w
}

test.each(['requirements', 'bindings', 'parsing'])('missing %s blocks review and opens the existing completion entry', async missing => {
  const state = data()
  if (missing === 'requirements') state.checklist.execution_available = false
  if (missing === 'bindings') state.bindings.state = 'stale'
  if (missing === 'parsing') state.documents.documents[0]!.parse_status = 'queued'
  const w = setup(state); await flushPromises()
  expect(w.get('[data-test="start-prepared-review"]').attributes('disabled')).toBeDefined()
  const action = w.findAll('button').find(b => b.text().includes(missing === 'requirements' ? '去确认要求' : missing === 'bindings' ? '去确认对应' : '查看资料'))!
  await action.trigger('click')
  expect(w.emitted(missing === 'requirements' ? 'checklist' : 'documents')).toHaveLength(1)
  expect(w.emitted('start')).toBeUndefined()
  expect(apiRequest.mock.calls.every(([, , options]) => !options?.method || options.method === 'GET')).toBe(true)
})

test('same-revision change clears readiness immediately and requires the new matching versions', async () => {
  const state = data(); const w = setup(state); await flushPromises()
  expect(w.text()).toContain('含税'); expect(w.text()).toContain('含运费时适用'); expect(w.text()).toContain('可选')
  expect(w.get('[data-test="start-prepared-review"]').attributes('disabled')).toBeUndefined()
  let release!: () => void
  apiRequest.mockImplementation((path: string) => path.endsWith('/documents')
    ? new Promise(resolve => { release = () => resolve(state.documents) })
    : Promise.resolve(path.endsWith('/checklist') ? state.checklist : { ...state.bindings, state: 'stale' }))
  await w.setProps({ bindingChanges: { snap: 1 } })
  expect(w.get('[data-test="start-prepared-review"]').attributes('disabled')).toBeDefined()
  expect(w.text()).not.toContain('360')
  release(); await flushPromises()
  expect(w.get('[data-test="start-prepared-review"]').attributes('disabled')).toBeDefined()
  expect(w.text()).toContain('未确认对应范围')
})

test('partial supplier association is executable but never presented as complete coverage', async () => {
  const state = data()
  state.documents.documents.push({ ...state.documents.documents[0]!, id: 'extra', supplier_name: '供应商B', original_name: 'B报价.xlsx' })
  const w = setup(state); await flushPromises()
  expect(w.get('[data-test="start-prepared-review"]').attributes('disabled')).toBeUndefined()
  expect(w.text()).toContain('供应商B')
  expect(w.text()).toContain('未确认对应范围，可能导致核验未完成')
  expect(w.text()).toContain('范围未覆盖或解析不完整的内容')
})
