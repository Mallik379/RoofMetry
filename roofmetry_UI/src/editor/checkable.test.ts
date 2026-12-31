import { expect, test } from 'vitest'
import { checkable, readValue, usualUnit, writeDifferenceOf, writeGap } from './checkable.ts'
import { EMPTY_OUTLINE, type Outline, type Result } from './types.ts'

const FT = 0.3048

test('reads feet and inches, and a wrong entry says what is expected', () => {
  const read = readValue(`32' 6"`, 'length', 'ft')
  expect(read).toMatchObject({ ok: true, unit: 'm' })
  expect(read.ok && read.value).toBeCloseTo(32.5 * FT)
  expect(readValue('9,91', 'length', 'm')).toEqual({ ok: true, value: 9.91, unit: 'm' })
  for (const wrong of ['', '32 6', 'long']) {
    const answer = readValue(wrong, 'length', 'ft')
    expect(!answer.ok && answer.message).toContain(`40' 6"`)
  }
})

test('reads areas and pitches', () => {
  expect(readValue('1,250.5', 'area', 'sqft')).toEqual({ ok: true, value: 1250.5, unit: 'sqft' })
  expect(readValue('15', 'area', 'squares')).toEqual({ ok: true, value: 15, unit: 'squares' })
  expect(readValue('6/12', 'pitch', 'pitch12')).toEqual({ ok: true, value: 6, unit: 'pitch12' })
  expect(['', '0', '1,2', 'big'].map((t) => readValue(t, 'area', 'sqft').ok)).toEqual(Array(4).fill(false))
  expect(['', 'steep'].map((t) => readValue(t, 'pitch', 'pitch12').ok)).toEqual([false, false])
  expect([usualUnit('area', 'ft'), usualUnit('area', 'm'), usualUnit('length', 'm')]).toEqual(['sqft', 'm2', 'm'])
})

test('says how far apart both numbers are', () => {
  expect([14, 12, 7, 0.4, -14].map((i) => writeGap(i * 0.0254, 'ft'))).toEqual([
    '1 ft 2 in', '1 ft', '7 in', '', '1 ft 2 in',
  ])
  expect(writeGap(-0.356, 'm')).toBe('0.36 m')
  expect(writeDifferenceOf(43.2 * FT, 42 * FT, 'length', 'ft')).toBe('+1 ft 2 in')
  expect(writeDifferenceOf(6, 6, 'pitch', 'ft')).toBe('Same')
  expect(writeDifferenceOf(5, 6.5, 'pitch', 'ft')).toBe('−1.5/12')
  expect(writeDifferenceOf(100, 110, 'area', 'm')).toBe('−10.0 m²')
})

test('every number of the drawing can be chosen by a name of its own', () => {
  const outline: Outline = {
    ...EMPTY_OUTLINE,
    corners: { a: { x: 0, y: 0 }, b: { x: 40, y: 0 }, c: { x: 90, y: 0 }, d: { x: 90, y: 60 }, e: { x: 0, y: 60 } },
    sections: [{
      id: 's1', label: 'A', corners: ['a', 'b', 'c', 'd', 'e'],
      pitch12: 6, low_edge: null, downhill_deg: null, pitch_source: null,
    }],
  }
  const edge = (key: string) => ({ key, type: 'eave', length_m: 2 })
  const result = {
    sections: [{ id: 's1', label: 'A', pitch12: 6, area_m2: 9 }],
    edges: ['a|b', 'b|c', 'gone|x'].map(edge),
    totals: { area_m2: 9, lengths: { eave: { count: 2, length_m: 4, estimated_m: 0 } } },
  } as unknown as Result
  expect(checkable(outline, result).map((c) => c.name)).toEqual([
    'Roof area', 'Eave, all together', 'Top eave of section A (1)', 'Top eave of section A (2)',
    'Pitch of section A', 'Area of section A',
  ])
})
