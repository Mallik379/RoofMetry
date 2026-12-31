import { expect, test } from 'vitest'
import type { Report } from '../api/reports.ts'
import { isOutOfDate, nameOfReport, wasteLevels } from './reportWords.ts'

const report = (product: Report['product'], version: number, measurement_version: number): Report => ({
  id: `${product}${version}`, product, version, measurement_version,
  size_bytes: 1, created_at: '', reason: 'first',
})

test('a report is out of date when the roof was changed or confirmed again', () => {
  const list = [report('roof', 2, 2), report('gutter', 1, 2), report('roof', 1, 1)]
  expect(isOutOfDate([], 1, false)).toBe(false)
  expect(isOutOfDate(list, 2, true)).toBe(false)
  expect(isOutOfDate(list, 2, false)).toBe(true)
  expect(isOutOfDate(list, 3, true)).toBe(true)
  expect(isOutOfDate([report('roof', 3, 3), ...list], 3, true)).toBe(true) // the gutters are old
})

test('names and waste levels', () => {
  expect([nameOfReport(report('roof', 2, 1)), nameOfReport(report('gutter', 1, 1))])
    .toEqual(['Report 2', 'Gutters report 1'])
  expect(wasteLevels(10)).toEqual([0, 5, 10, 12, 15, 17, 20])
  expect(wasteLevels(12.5)).toEqual([0, 5, 10, 12, 12.5, 15, 17, 20])
})
