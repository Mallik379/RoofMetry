import { expect, test } from 'vitest'
import { formatArea, formatDistance, formatLength, formatSquares, toFeet, toSquareFeet } from './units.ts'

test('one foot is 0.3048 m', () => {
  expect(toFeet(0.3048)).toBe(1)
  expect(toSquareFeet(0.3048 * 0.3048 * 100)).toBeCloseTo(100, 9)
})

test('areas, lengths and squares are written in the units of the project', () => {
  expect(formatArea(139.6333, 'ft')).toBe('1,503 sq ft')
  expect(formatArea(89.44, 'm')).toBe('89.4 m²')
  expect(formatLength(12.8016, 'ft')).toBe('42.0 ft')
  expect(formatLength(10, 'm')).toBe('10.00 m')
  expect(formatLength(-0.001, 'm')).toBe('0.00 m')
  expect(formatDistance(18.3, 'ft')).toBe('60 ft')
  expect(formatDistance(18.3, 'm')).toBe('18 m')
  expect(formatSquares(139.6333)).toBe('15.0 squares')
})
