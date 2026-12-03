import type { ChecklistRule } from './api'

export const operatorLabels: Record<string, string> = {
  eq: '等于', gte: '至少', lte: '最多', gt: '大于', lt: '小于', between: '区间',
}
export const calendarLabels: Record<string, string> = { natural_days: '自然日', working_days: '工作日', months: '月' }
export const taxLabels: Record<string, string> = { included: '含税', excluded: '不含税', unspecified: '口径未定' }

export function ruleSummary(rule: ChecklistRule): string {
  const operator = operatorLabels[rule.operator ?? ''] ?? ''
  const amount = rule.operator === 'between' ? `${rule.lower ?? '?'} ~ ${rule.upper ?? '?'}` : String(rule.value ?? '?')
  switch (rule.type) {
    case 'numeric': return `${operator} ${amount} ${rule.unit ?? ''}`.trim()
    case 'money': return `${operator} ${amount} ${rule.currency ?? ''} / ${rule.per_unit ?? ''}（${taxLabels[rule.tax_basis ?? 'unspecified']}）`
    case 'enum': return `${rule.operator === 'in' ? '属于' : '等于'} ${(rule.values ?? []).join('、')}`
    case 'presence': return `${rule.must_be_present === false ? '不得出现' : '须提供'} ${rule.description ?? ''}`
    case 'duration': return `${operator} ${amount} ${calendarLabels[rule.calendar ?? 'natural_days']}（自 ${rule.start_event ?? '?'} 起）`
    case 'manual': return rule.instruction ?? ''
  }
}
