import { expect, test } from 'vitest'
import { formatChange, formatDate } from './dates.ts'

test('the last change in words', () => {
  const now = new Date(2026, 2, 9, 9, 0)
  const at = (...parts: [number, number, number, number, number]) => new Date(...parts).toISOString()
  expect(formatChange(at(2026, 2, 9, 7, 5), now)).toBe('Today, 07:05')
  expect(formatChange(at(2026, 2, 8, 23, 59), now)).toBe('Yesterday')
  expect(formatChange(at(2026, 0, 3, 12, 0), now)).toBe('Jan 3')
  expect(formatChange(at(2025, 11, 31, 12, 0), now)).toBe('Dec 31, 2025')
})

test('a day without a time stays that day in every time zone', () => {
  expect(formatDate('2026-12-12')).toBe('Dec 12, 2026')
  expect(formatDate('2027-01-01')).toBe('Jan 1, 2027')
})
