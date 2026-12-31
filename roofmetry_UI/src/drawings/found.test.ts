import { expect, test } from 'vitest'
import type { Proposals } from '../api/proposals.ts'
import { moveCorner } from '../editor/outline.ts'
import { EMPTY_OUTLINE } from '../editor/types.ts'
import { addFaces, pitchWords, pointsOfFace, scaleWords, sectionOver, takeScale } from './found.ts'

/** Two faces of a gable that share their ridge. */
const FOUND: Proposals = {
  status: 'found', code: null, message: null, warnings: [],
  corners: {
    p1: { x: 100, y: 100 }, p2: { x: 500, y: 100 }, p3: { x: 500, y: 300 },
    p4: { x: 100, y: 300 }, p5: { x: 500, y: 500 }, p6: { x: 100, y: 500 },
  },
  faces: [
    { id: 'f1', corners: ['p1', 'p2', 'p3', 'p4'], group: 1, pitch12: 6, pitch_from: 'face' },
    { id: 'f2', corners: ['p4', 'p3', 'p5', 'p6'], group: 1, pitch12: null, pitch_from: null },
  ],
  scale: {
    words: '1/8" = 1\'-0"', from: 'words', m_per_px: 0.02,
    references: [
      { id: 'scale_across', a: { x: 0, y: 0 }, b: { x: 100, y: 0 }, length_m: 2 },
      { id: 'scale_down', a: { x: 0, y: 0 }, b: { x: 0, y: 100 }, length_m: 2 },
    ],
  },
  dimensions: { found: 2, agree: 2 },
}
const [first, second] = FOUND.faces as [Proposals['faces'][0], Proposals['faces'][0]]

test('faces side by side share their corners, and bring their pitch', () => {
  const all = addFaces(EMPTY_OUTLINE, FOUND, FOUND.faces)
  expect(Object.keys(all.corners)).toHaveLength(6)
  expect(all.sections.map((s) => [s.label, s.pitch12])).toEqual([['A', 6], ['B', null]])
  const oneByOne = addFaces(addFaces(EMPTY_OUTLINE, FOUND, [first]), FOUND, [second])
  expect(oneByOne).toEqual(all)
})

test('a face is never added twice, also not after its corner was corrected', () => {
  const one = addFaces(EMPTY_OUTLINE, FOUND, [first])
  expect(addFaces(one, FOUND, [first])).toBe(one)
  const corrected = moveCorner(one, one.sections[0]!.corners[0]!, { x: 80, y: 90 })
  expect(sectionOver(corrected, pointsOfFace(FOUND, first))?.label).toBe('A')
  expect(sectionOver(corrected, pointsOfFace(FOUND, second))).toBeNull()
})

test('the scale becomes two ordinary lengths', () => {
  const next = takeScale(EMPTY_OUTLINE, FOUND.scale!)
  expect(next.references.map((r) => [r.id, r.length_m])).toEqual([['r1', 2], ['r2', 2]])
})

test('words for the scale and the pitches', () => {
  expect(scaleWords(FOUND)).toBe('Found on the sheet: 1/8" = 1\'-0". All 2 written lengths fit it.')
  expect(scaleWords({ ...FOUND, dimensions: { found: 3, agree: 1 } })).toContain('1 of 3 written lengths fit it.')
  expect(pitchWords(FOUND.faces)).toBe('The drawing gives a pitch for 1 face. 1 face still needs one.')
  expect(pitchWords([second])).toContain('No pitch was found')
  expect(pitchWords([first])).toContain('for every face')
})
