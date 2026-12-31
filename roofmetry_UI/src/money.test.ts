import { expect, test } from 'vitest'
import { formatMoney, readMoney, writeMoney } from './money.ts'

test('amounts are shown without empty cents', () => {
  expect(formatMoney(4500, 'USD')).toBe('$45')
  expect(formatMoney(4550, 'USD')).toBe('$45.50')
  expect(formatMoney(120000, 'EUR')).toBe('€1,200')
})

test('amounts are read as people type them', () => {
  expect(['45', '$45.5', '1,200', '0.99'].map((t) => readMoney(t, 'USD'))).toEqual([4500, 4550, 120000, 99])
  expect(['', '0', '-3', '4.505', '4,5', '1e3', 'free'].map((t) => readMoney(t, 'USD'))).toEqual(Array(7).fill(null))
  expect(writeMoney(4550, 'USD')).toBe('45.50')
  expect(writeMoney(4500, 'USD')).toBe('45')
})
