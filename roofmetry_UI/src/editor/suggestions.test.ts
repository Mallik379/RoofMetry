import { expect, test } from 'vitest'
import { edgesOf } from './outline.ts'
import { doubtsFor, putOnLine } from './suggestions.ts'
import { EMPTY_OUTLINE, type Outline } from './types.ts'

const section = { id: 's1', label: 'A', pitch12: null, low_edge: null, downhill_deg: null, pitch_source: null }
const outline: Outline = {
  ...EMPTY_OUTLINE,
  corners: { c1: { x: 0, y: 0 }, c2: { x: 100, y: 0 }, c3: { x: 100, y: 80 }, c4: { x: 0, y: 80 } },
  sections: [{ ...section, corners: ['c1', 'c2', 'c3', 'c4'] }],
}
const top = edgesOf(outline).find((e) => e.key === 'c1|c2')!
const line = { a: { x: 0, y: -10 }, b: { x: 100, y: -12 } }
const doubt = { edge_key: 'c1|c2', reason: 'x', line, decision: null }

test('both corners go to the suggestion, whichever way round it was given', () => {
  const moved = { ...outline.corners, c1: line.a, c2: line.b }
  expect(putOnLine(outline, top, line).corners).toEqual(moved)
  expect(putOnLine(outline, top, { a: line.b, b: line.a }).corners).toEqual(moved)
})

test('doubts: gone edges are left out, and an undone suggestion is open again', () => {
  const settled = (o: Outline, decision: 'used' | 'kept' | null) => doubtsFor([{ ...doubt, decision }], edgesOf(o))[0]!.settled
  expect(doubtsFor([{ ...doubt, edge_key: 'c1|c9' }, doubt], edgesOf(outline)).map((d) => d.number)).toEqual([1])
  expect(settled(outline, null)).toBe(false)
  expect(settled(outline, 'kept')).toBe(true)
  expect(settled(outline, 'used')).toBe(false)
  expect(settled(putOnLine(outline, top, line), 'used')).toBe(true)
})
