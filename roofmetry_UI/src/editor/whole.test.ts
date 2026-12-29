import { expect, test } from 'vitest'
import { addSection, edgesOf, findSnap } from './outline.ts'
import { EditorStore } from './store.ts'
import { EMPTY_OUTLINE, type Outline } from './types.ts'
import { moveRoof, splitSection } from './whole.ts'

const image = { width: 400, height: 300 }
const drawn = (points: [number, number][]) =>
  addSection(EMPTY_OUTLINE, points.map(([x, y]) => ({ at: { x, y }, snap: null }))).outline
const box: Outline = {
  ...drawn([[100, 100], [300, 100], [300, 200], [100, 200]]),
  edge_notes: { 'c1|c2': { type: 'eave', review: 'estimated' } },
}
const at = (o: Outline, x: number, y: number) => findSnap(o, { x, y }, 6)!

test('the whole roof moves, keeps its shape and stays on the image', () => {
  const o = moveRoof(box, box.corners, 12, -7, image)
  expect(o.corners.c1).toEqual({ x: 112, y: 93 })
  expect(o.corners.c3).toEqual({ x: 312, y: 193 })
  expect(o.edge_notes).toEqual({ 'c1|c2': { type: 'eave', review: null } })
  expect(moveRoof(box, box.corners, 500, -500, image).corners.c2).toEqual({ x: 400, y: 0 })
  expect(moveRoof(box, box.corners, 0, 0, image)).toBe(box)
})

test('a section is split between two places on its border, and undone in one step', () => {
  const store = new EditorStore({ outline: box, revision: 1, result: null, status: 'draft' }, {
    save: () => new Promise(() => {}),
    load: () => new Promise(() => {}),
  })
  store.change((o) => {
    const split = splitSection(o, at(o, 100, 150), at(o, 300, 150))
    return split.ok ? split.outline : o
  })
  const o = store.get().outline
  expect(o.sections.map((s) => [s.label, s.corners])).toEqual([
    ['A', ['c6', 'c3', 'c4', 'c5']],
    ['B', ['c5', 'c1', 'c2', 'c6']],
  ])
  expect(edgesOf(o).filter((e) => e.sections.length === 2).map((e) => e.key)).toEqual(['c5|c6'])
  store.undo()
  expect(store.get().outline).toBe(box)
})

test('a split keeps the pitch on both sides and the low edge where it lies', () => {
  const low: Outline = {
    ...box,
    sections: [{ ...box.sections[0]!, pitch12: 6, pitch_source: 'person', low_edge: ['c1', 'c2'] }],
  }
  const split = splitSection(low, at(low, 100, 150), at(low, 300, 150))
  expect(split.ok && split.outline.sections.map((s) => [s.pitch12, s.low_edge])).toEqual([
    [6, null], [6, ['c1', 'c2']],
  ])
})

test('places on one side, one place twice, and a line outside change nothing', () => {
  const message = (o: Outline, a: [number, number], b: [number, number]) => {
    const split = splitSection(o, at(o, ...a), at(o, ...b))
    return split.ok ? 'split' : split.message
  }
  expect(message(box, [150, 100], [250, 100])).toContain('does not run through')
  expect(message(box, [100, 100], [100, 100])).toContain('two different places')
  const u = drawn([[0, 0], [300, 0], [300, 200], [200, 200], [200, 80], [100, 80], [100, 200], [0, 200]])
  expect(message(u, [100, 200], [200, 200])).toContain('does not run through')
  expect(message(u, [100, 80], [100, 0])).toBe('split')
})
