import { expect, test } from 'vitest'
import { placeOfIssue, readWaste, stepOf, textOf, whyMissing } from './issues.ts'
import { EMPTY_OUTLINE, type Issue, type Outline, type Result, type Section } from './types.ts'

const section = (pitch12: number | null): Section => ({
  id: 's1', label: 'A', corners: ['c1', 'c2', 'c3'],
  pitch12, low_edge: null, downhill_deg: null, pitch_source: null,
})
const outline: Outline = {
  ...EMPTY_OUTLINE,
  corners: { c1: { x: 0, y: 0 }, c2: { x: 90, y: 0 }, c3: { x: 90, y: 60 } },
  sections: [section(null)],
}
const issue = (code: string, message: string, edge_key: string | null = null): Issue => ({
  level: 'blocker', code, message, section_id: null, edge_key,
})
const result = (m_per_px: number | null, plan: number | null) =>
  ({
    scale: { m_per_px },
    sections: [{ id: 's1', label: 'A', plan_area_m2: plan, area_m2: null }],
    edges: [{ key: 'c1|c2', type: 'eave', unclear: 'shadow' }],
  }) as unknown as Result

test('no ids of edges or corners reach the person', () => {
  const texts = [
    textOf(issue('unclear_edge', 'Edge c1|c2 lies in deep shadow. Look.', 'c1|c2'), outline, result(1, 1)),
    textOf(issue('crowded_edge', 'More than two sections share the edge c1|c2. Each edge can …', 'c1|c2'), outline, null),
    textOf(issue('planes_disagree', 'Section A and section B do not meet along edge c1|c2. Check.', 'c1|c2'), outline, null),
    textOf(issue('near_corners', 'Corners c1 and c2 are almost on top of each other.', 'c1|c2'), outline, null),
  ]
  expect(texts).toEqual([
    'Top eave of section A: This edge is in deep shadow.',
    'More than two sections share one edge. Each edge can …',
    'Section A and section B do not meet along their shared edge. Check.',
    'Corners 1 and 2 are almost on top of each other.',
  ])
})

test('an item knows its place and its step', () => {
  expect(placeOfIssue(issue('unclear_edge', '', 'c1|c2'), outline)).toHaveLength(2)
  expect(placeOfIssue({ ...issue('no_pitch', ''), section_id: 's1' }, outline)).toHaveLength(3)
  expect(placeOfIssue(issue('no_scale', ''), outline)).toEqual([])
  expect(stepOf(issue('no_scale', ''))).toBe('scale')
  expect(stepOf(issue('something_new', ''))).toBeNull()
})

test('a missing number says why', () => {
  expect(whyMissing(0, true, EMPTY_OUTLINE, null)).toBeNull()
  expect(whyMissing(null, true, EMPTY_OUTLINE, null)).toBe('Nothing is drawn yet.')
  expect(whyMissing(null, false, outline, result(null, null))).toBe('The image has no scale yet.')
  expect(whyMissing(null, true, outline, result(1, 5))).toBe('Section A has no pitch yet.')
  expect(whyMissing(null, false, outline, result(1, null))).toContain('cannot be measured')
})

test('reads the waste allowance', () => {
  expect(['10', '12.5 %', '0', '100'].map(readWaste)).toEqual([10, 12.5, 0, 100])
  expect(['', '-1', '101', 'ten'].map(readWaste)).toEqual([null, null, null, null])
})

test('different dates of photo and heights, whichever is newer', () => {
  const text = (code: string, message: string) => textOf(issue(code, message), outline, null)
  expect(text('photo_newer_than_heights', 'The photo (2024) is newer than the roof heights (2018). Check'))
    .toBe('The roof heights are from 2018 and the photo is from 2024. Check that the roof was not changed in between.')
  expect(text('heights_newer_than_photo', 'The roof heights (2025) are newer than the photo (2021). Check'))
    .toContain('The roof heights are from 2025 and the photo is from 2021.')
  expect(text('photo_newer_than_heights', 'The photo (2025) is newer than the roof heights (2025). Check'))
    .toContain('The photo is from later in 2025 than the roof heights.')
})
