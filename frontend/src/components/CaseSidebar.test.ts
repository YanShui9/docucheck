// @vitest-environment jsdom
import { expect, test } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import CaseSidebar from './CaseSidebar.vue'
test('read-only members can navigate every task without creating one', async () => {
  const wrapper = mount(CaseSidebar, { props: { projects: [{ id: 'p', name: '采购', role: 'viewer', created_at: '' }, { id: 'other', name: '另一工作区', role: 'owner', created_at: '' }], cases: ['a', 'b'].map(id => ({ id, project_id: 'p', revision: 0, created_at: '2026-11-06T00:00:00Z' })), selectedProjectId: 'p', selectedCaseId: 'a', canWrite: false, busy: false } })
  expect(wrapper.findAll('.case-item')).toHaveLength(2)
  await wrapper.findAll('.case-item')[1]!.trigger('click')
  expect(wrapper.emitted('selectCase')![0]).toEqual(['b'])
  expect(wrapper.get('.sidebar-shortcuts button').attributes('disabled')).toBeDefined()
  await wrapper.findAll('.workspace-group-button')[0]!.trigger('click')
  expect(wrapper.findAll('.case-item')).toHaveLength(0)
  expect(wrapper.emitted('selectProject')).toBeUndefined()
  await wrapper.findAll('.workspace-group-button')[1]!.trigger('click')
  expect(wrapper.emitted('selectProject')![0]).toEqual(['other'])
  wrapper.unmount()
})

test('Ctrl+K filters loaded tasks by archive status and returns focus after keyboard selection', async () => {
  const wrapper = mount(CaseSidebar, { attachTo: document.body, props: {
    projects: [{ id: 'p', name: '办公采购', role: 'viewer', created_at: '' }],
    cases: [{ id: 'old', project_id: 'p', revision: 5, created_at: '2026-11-06T00:00:00Z', archived_at: '2026-11-07T00:00:00Z' }],
    taskTitles: { old: '会议终端' }, selectedProjectId: 'p', selectedCaseId: null, canWrite: false, busy: false,
  } })
  try {
    const trigger = wrapper.get<HTMLButtonElement>('button[aria-haspopup="dialog"]')
    trigger.element.focus()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, cancelable: true }))
    await flushPromises()
    const dialog = new DOMWrapper(document.querySelector('.task-search-dialog')!)
    const input = dialog.get<HTMLInputElement>('[role="combobox"]')
    expect(document.activeElement).toBe(input.element)
    await input.setValue('终端')
    expect(dialog.find('[role="option"]').exists()).toBe(false)
    await dialog.findAll('button').find(button => button.text() === '已归档')!.trigger('click')
    expect(dialog.get('[role="option"] mark').text()).toBe('终端')
    await input.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('selectCase')).toEqual([['old']])
    expect(wrapper.emitted('selectProject')).toBeUndefined()
    await flushPromises()
    expect(document.activeElement).toBe(trigger.element)
  } finally { wrapper.unmount() }
})

test('search selects a matching workspace through the existing project event', async () => {
  const wrapper = mount(CaseSidebar, { attachTo: document.body, props: {
    projects: [{ id: 'p', name: '办公采购', role: 'owner', created_at: '' }, { id: 'other', name: '网络设备', role: 'viewer', created_at: '' }],
    cases: [], selectedProjectId: 'p', selectedCaseId: null, canWrite: true, busy: false, compact: true,
  } })
  try {
    await wrapper.get('button[aria-haspopup="dialog"]').trigger('click')
    const dialog = new DOMWrapper(document.querySelector('.task-search-dialog')!)
    const input = dialog.get('[role="combobox"]')
    await input.setValue('采购')
    await input.setValue('网络')
    await input.trigger('keydown', { key: 'ArrowDown' })
    await input.trigger('keydown', { key: 'Enter' })
    expect(wrapper.emitted('selectProject')).toEqual([['other']])
    expect(wrapper.emitted('selectCase')).toBeUndefined()
    expect(wrapper.emitted('close')).toEqual([[]])
  } finally { wrapper.unmount() }
})
