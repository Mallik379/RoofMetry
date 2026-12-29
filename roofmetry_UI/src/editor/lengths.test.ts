import { expect, test } from 'vitest'
import { readLength, writeDifference, writeLength } from './lengths.ts'

const feet = (text: string) => {
  const read = readLength(text, 'ft')
  return read.ok ? Math.round((read.m / 0.3048) * 1e6) / 1e6 : null
}

test.each([
  ['40', 40], ['40.5', 40.5], [`40' 6"`, 40.5], [`40'6`, 40.5], [`40'6"`, 40.5],
  ['  40  ', 40], ['40 ft', 40], ['40ft', 40], [`40'`, 40], ['40 ft 6 in', 40.5],
  [`40' - 6"`, 40.5], ['40’ 6”', 40.5], ["40' 6''", 40.5], ['18"', 1.5], ['6 in', 0.5],
  [`10' 6 1/2"`, 10.541667], [`3' 1/2"`, 3.041667], ['.5', 0.5], [`40' 0"`, 40],
])('reads %s as %f feet', (text, expected) => expect(feet(text)).toBeCloseTo(expected, 5))

test.each([
  '', ' ', 'abc', '40 6', '-4', '0', `0' 0"`, `40' 12"`, '4 0', '1,200', `40" 6'`, '40 m', '1e3',
  '6 1/2', `1' 1/0"`, 'NaN', '40.5.1', `40.5' 6"`,
])('refuses %s with a sentence', (text) => {
  const read = readLength(text, 'ft')
  expect(read.ok).toBe(false)
  expect(!read.ok && read.message.length).toBeGreaterThan(10)
})

test('metres are a decimal number', () => {
  expect(readLength('12.35', 'm')).toEqual({ ok: true, m: 12.35 })
  expect(readLength('12,35 m', 'm')).toEqual({ ok: true, m: 12.35 })
  for (const wrong of [`40' 6"`, '1,200', '12 ft', 'x', '0']) {
    expect(readLength(wrong, 'm').ok).toBe(false)
  }
})

test('writes lengths and differences', () => {
  expect(writeLength(40 * 0.3048, 'ft')).toBe('40 ft')
  expect(writeLength(40.5 * 0.3048, 'ft')).toBe('40.5 ft')
  expect(writeLength(12, 'm')).toBe('12 m')
  expect([-0.5, 0.44, 0.04, -0.04].map(writeDifference)).toEqual(['−0.5%', '+0.4%', '0.0%', '0.0%'])
})
