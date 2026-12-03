// @vitest-environment jsdom
import { Blob as NodeBlob } from 'node:buffer'
import { expect, test, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { utils, write } from 'xlsx'
import SpreadsheetPreview from './SpreadsheetPreview.vue'

test('opens real workbook bytes, keeps cell text inert, and browses sheets and later rows', async () => {
  const book = utils.book_new()
  const quote = utils.aoa_to_sheet([['报价', '<img src=x onerror=alert(1)>'], ['数量', 10]])
  quote.B3 = { t: 'n', f: 'B2*4680', v: 46800 }
  quote['!ref'] = 'A1:B3'
  utils.book_append_sheet(book, quote, '报价')
  utils.book_append_sheet(book, utils.aoa_to_sheet(Array.from({ length: 61 }, (_, i) => [`配置 ${i + 1}`])), '参数')
  const blob = new NodeBlob([write(book, { type: 'array', bookType: 'xlsx' })]) as unknown as Blob
  const wrapper = mount(SpreadsheetPreview, { props: { blob } })
  await vi.waitFor(() => expect(wrapper.find('table').exists()).toBe(true))
  expect(wrapper.text()).toContain('<img src=x onerror=alert(1)>')
  expect(wrapper.find('img').exists()).toBe(false)
  expect(wrapper.text()).toContain('=B2*4680')
  await wrapper.get('select').setValue('参数')
  expect(wrapper.text()).toContain('配置 50')
  expect(wrapper.text()).not.toContain('配置 51')
  await wrapper.findAll('button')[1]!.trigger('click')
  expect(wrapper.text()).toContain('配置 51')
  expect(wrapper.text()).toContain('配置 61')
  await wrapper.get('select').setValue('报价')
  expect(wrapper.text()).toContain('1 / 1')
  wrapper.unmount()
})
