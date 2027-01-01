import { expect, test } from 'vitest'
import { estimateOpen, findHiddenCorner, openEdges, placeHiddenCorner } from './hidden.ts'
import { edgesOf, moveCorner } from './outline.ts'
import { setReview } from './slopes.ts'
import { EMPTY_OUTLINE, type Outline, type Result } from './types.ts'

const image = { width: 500, height: 400 }
/** A rectangle whose right upper corner, at 300 / 100, is hidden: drawn as c2 to c3. */
const cut: Outline = {
  ...EMPTY_OUTLINE,
  corners: {
    c1: { x: 100, y: 100 }, c2: { x: 260, y: 100 }, c3: { x: 300, y: 150 },
    c4: { x: 300, y: 300 }, c5: { x: 100, y: 300 },
  },
  sections: [{
    id: 's1', label: 'A', corners: ['c1', 'c2', 'c3', 'c4', 'c5'],
    pitch12: 6, low_edge: ['c4', 'c5'], downhill_deg: null, pitch_source: 'person',
  }],
}
const edge = (o: Outline, key: string) => edgesOf(o).find((e) => e.key === key)!

test('the hidden corner goes where the two visible edges would meet', () => {
  const found = findHiddenCorner(cut, edge(cut, 'c1|c2'), edge(cut, 'c3|c4'), image)
  expect(found).toEqual({ ok: true, at: { x: 300, y: 100 }, keep: 'c2', drop: 'c3' })
  if (!found.ok) return
  const o = placeHiddenCorner(cut, found)
  expect(o.sections[0]!.corners).toEqual(['c1', 'c2', 'c4', 'c5'])
  expect(o.corners.c2).toEqual({ x: 300, y: 100 })
  expect(o.edge_notes).toEqual({
    'c1|c2': { type: null, review: 'estimated' },
    'c2|c4': { type: null, review: 'estimated' },
  })
})

test('a chosen corner moves to the crossing of any two edges', () => {
  const found = findHiddenCorner(cut, edge(cut, 'c1|c2'), edge(cut, 'c3|c4'), image, 'c5')
  expect(found).toMatchObject({ ok: true, keep: 'c5', drop: null, at: { x: 300, y: 100 } })
})

test('nearly parallel lines, a crossing outside, and edges that meet already are explained', () => {
  const message = (o: Outline, a: string, b: string) => {
    const found = findHiddenCorner(o, edge(o, a), edge(o, b), image)
    return found.ok ? '' : found.message
  }
  expect(message(cut, 'c1|c2', 'c4|c5')).toContain('almost the same way')
  const slanted = moveCorner(cut, 'c4', { x: 300, y: 270 }) // 8.5°
  expect(message(slanted, 'c1|c2', 'c4|c5')).toContain('almost the same way')
  const steeper = moveCorner(cut, 'c4', { x: 300, y: 260 }) // 11.3°, meets far away
  expect(message(steeper, 'c1|c2', 'c4|c5')).toContain('outside the image')
  expect(message(cut, 'c1|c5', 'c1|c2')).toContain('meet at a corner already')
})

test('the rest is marked as estimated, and nothing that was decided or is clear', () => {
  const flagged = (key: string, unclear: 'shadow' | 'no_clear_line' | null) => {
    const { a, b } = edge(cut, key)
    return { key, a, b, unclear }
  }
  const result = {
    edges: [
      flagged('c2|c3', 'shadow'), flagged('c1|c5', 'no_clear_line'), flagged('c3|c4', 'shadow'),
      flagged('c1|c2', null),
    ],
  } as unknown as Result
  const decided = { ...setReview(cut, 'c3|c4', 'confirmed') }
  const typed: Outline = { ...decided, edge_notes: { ...decided.edge_notes, 'c1|c5': { type: 'rake', review: null } } }
  const after = estimateOpen(typed, result)
  expect(after.edge_notes).toEqual({
    'c2|c3': { type: null, review: 'estimated' },
    'c1|c5': { type: 'rake', review: 'estimated' },
    'c3|c4': { type: null, review: 'confirmed' },
  })
  expect(openEdges(after, result)).toEqual([])
  expect(estimateOpen(after, result)).toBe(after)
  expect(estimateOpen(cut, null)).toBe(cut)
})

test('open edges: flagged and without a decision, also before the server answers', () => {
  const flagged = (key: string, unclear: 'shadow' | null) => {
    const { a, b } = edge(cut, key)
    return { key, a, b, unclear }
  }
  const result = {
    edges: [flagged('c2|c3', 'shadow'), flagged('c1|c5', 'shadow'), flagged('c1|c2', null)],
  } as unknown as Result
  expect(openEdges(cut, result).map((e) => e.key)).toEqual(['c1|c5', 'c2|c3'])
  const decided = setReview(cut, 'c2|c3', 'confirmed')
  expect(openEdges(decided, result).map((e) => e.key)).toEqual(['c1|c5'])
  // Moving a corner is a new place, so the decision is open again.
  const moved = moveCorner(decided, 'c3', { x: 310, y: 150 })
  expect(openEdges(moved, result)).toHaveLength(2)
  expect(openEdges(cut, null)).toEqual([])
})
