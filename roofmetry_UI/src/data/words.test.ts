import { expect, test } from 'vitest'
import { amounts, size, TIMES, timeName, timesWith } from './words.ts'

test('times', () => {
  expect([null, 45, 365, 730].map(timeName)).toEqual(['Never', '45 days', '1 year', '2 years'])
  expect(timesWith(null)).toBe(TIMES)
  expect(timesWith(200)).toEqual([90, 180, 200, 365, 730, 1095, 1825, 3650])
})

test('amounts and sizes', () => {
  expect(amounts({ projects: 1, requests: 0 })).toBe('1 project and 0 requests')
  expect([1, 25_400, 3_460_000, 2_000_000_000].map(size)).toEqual(['1 KB', '25 KB', '3.5 MB', '2.0 GB'])
})
