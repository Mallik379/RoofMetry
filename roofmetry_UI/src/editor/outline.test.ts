import { expect, test } from 'vitest'
import {
  addSection, contains, deleteCorner, deleteSection, dropCorner, edgesOf, findSnap, joinCorners,
  middleOf, moveCorner, nextLabel, pointsOf, sectionAt, splitSide, straighten, type NewCorner,
} from './outline.ts'
import { EditorStore } from './store.ts'
import { EMPTY_OUTLINE, type Outline, type Section } from './types.ts'

const free = (...points: [number, number][]): NewCorner[] =>
  points.map(([x, y]) => ({ at: { x, y }, snap: null }))

/** Section A, 200 × 80, drawn from its top left corner: c1 c2 c3 c4. */
const one = addSection(EMPTY_OUTLINE, free([100, 100], [300, 100], [300, 180], [100, 180])).outline

/** The gable: B is drawn below A, its upper corners a few pixels off those of A. */
function gable(): Outline {
  const drawn = ([[103, 178], [298, 183], [300, 260], [100, 260]] as const).map(([x, y]) => ({
    at: { x, y },
    snap: findSnap(one, { x, y }, 10),
  }))
  return addSection(one, drawn).outline
}

const section = (o: Outline, label: string): Section => o.sections.find((s) => s.label === label)!
const store = (outline: Outline) =>
  new EditorStore({ outline, revision: 1, result: null, status: 'draft' }, {
    save: () => new Promise(() => {}),
    load: () => new Promise(() => {}),
  })

test('two sections that touch share their corners: one edge in the middle, not two', () => {
  const o = gable()
  expect(Object.keys(o.corners)).toHaveLength(6)
  expect(section(o, 'B').corners).toEqual(['c4', 'c3', 'c5', 'c6'])
  const edges = edgesOf(o)
  expect(edges).toHaveLength(7)
  expect(edges.filter((e) => e.sections.length === 2).map((e) => e.key)).toEqual(['c3|c4'])
})

test('joining two sections, and undoing it', () => {
  const s = store(one)
  s.change(gable)
  expect(s.get().outline.sections).toHaveLength(2)
  s.undo()
  expect(s.get().outline).toEqual(one)
})

test('a corner on a shared edge goes into both sections, and undoing it', () => {
  const s = store(gable())
  s.change((o) => splitSide(o, { x: 160, y: 180 }).outline)
  const o = s.get().outline
  expect(section(o, 'A').corners).toEqual(['c1', 'c2', 'c3', 'c7', 'c4'])
  expect(section(o, 'B').corners).toEqual(['c4', 'c7', 'c3', 'c5', 'c6'])
  expect(edgesOf(o).filter((e) => e.sections.length === 2)).toHaveLength(2)
  s.undo()
  expect(s.get().outline).toEqual(gable())
})

test('moving a shared corner takes both sections along, and undoing it', () => {
  const s = store(gable())
  for (const x of [305, 310, 320]) s.change((o) => moveCorner(o, 'c3', { x, y: 185 }), 'corner c3')
  const o = s.get().outline
  for (const label of ['A', 'B']) {
    expect(pointsOf(o, section(o, label))).toContainEqual({ x: 320, y: 185 })
  }
  s.undo()
  expect(s.get().outline).toEqual(gable())
})

test('snapping: a corner within reach first, then a side, never the moved corner itself', () => {
  expect(findSnap(one, { x: 108, y: 105 }, 10)).toMatchObject({ kind: 'corner', id: 'c1' })
  expect(findSnap(one, { x: 200, y: 107 }, 10)).toEqual({ kind: 'edge', at: { x: 200, y: 100 } })
  expect(findSnap(one, { x: 200, y: 111 }, 10)).toBeNull()
  expect(findSnap(one, { x: 101, y: 101 }, 10, 'c1')).toBeNull()
})

test('splitting the low edge leaves the longer half as low edge', () => {
  const low = { ...one, sections: [{ ...one.sections[0]!, low_edge: ['c2', 'c1'] as [string, string] }] }
  expect(splitSide(low, { x: 160, y: 100 }).outline.sections[0]!.low_edge).toEqual(['c5', 'c2'])
  expect(splitSide(low, { x: 260, y: 100 }).outline.sections[0]!.low_edge).toEqual(['c1', 'c5'])
})

test('a section drawn against the middle of a side joins that side', () => {
  const drawn = ([[150, 100], [250, 100], [250, 40], [150, 40]] as const).map(([x, y]) => ({
    at: { x, y }, snap: findSnap(one, { x, y }, 5),
  }))
  const o = addSection(one, drawn).outline
  expect(section(o, 'A').corners).toEqual(['c1', 'c5', 'c6', 'c2', 'c3', 'c4'])
  expect(edgesOf(o).find((e) => e.key === 'c5|c6')?.sections).toEqual(['s1', 's2'])
})

test('dropping a corner on another joins them; on a side it becomes part of it', () => {
  const apart = addSection(one, free([310, 110], [400, 110], [400, 180], [310, 180])).outline
  const joined = dropCorner(apart, 'c5', { kind: 'corner', id: 'c2', at: { x: 300, y: 100 } })
  expect(joined.corners.c5).toBeUndefined()
  expect(section(joined, 'B').corners).toEqual(['c2', 'c6', 'c7', 'c8'])
  const onSide = dropCorner(apart, 'c5', { kind: 'edge', at: { x: 300, y: 140 } })
  expect(onSide.corners.c5).toEqual({ x: 300, y: 140 })
  expect(section(onSide, 'A').corners).toEqual(['c1', 'c2', 'c5', 'c3', 'c4'])
})

test('joining never pinches a section, and a side may disappear', () => {
  expect(joinCorners(one, 'c1', 'c3')).toBe(one)
  const triangle = joinCorners(one, 'c1', 'c2')
  expect(triangle.sections[0]!.corners).toEqual(['c2', 'c3', 'c4'])
  expect(joinCorners(triangle, 'c2', 'c3').sections).toEqual([])
})

test('deleting a corner keeps the low edge; the last corners take the section with them', () => {
  const o = gable()
  const low = { ...o, sections: o.sections.map((s) => ({ ...s, low_edge: s.label === 'A' ? ['c1', 'c2'] as [string, string] : null })) }
  const less = deleteCorner(low, 'c2')
  expect(section(less, 'A')).toMatchObject({ corners: ['c1', 'c3', 'c4'], low_edge: ['c1', 'c3'] })
  const gone = deleteCorner(less, 'c1')
  expect(gone.sections.map((s) => s.label)).toEqual(['B'])
  expect(Object.keys(deleteSection(o, 's1').corners).sort()).toEqual(['c3', 'c4', 'c5', 'c6'])
})

test('moving a corner clears the decisions on its edges, not their types', () => {
  const o: Outline = {
    ...one,
    edge_notes: {
      'c1|c2': { type: null, review: 'confirmed' },
      'c1|c4': { type: 'rake', review: 'estimated' },
      'c3|c4': { type: null, review: 'estimated' },
    },
  }
  const s = store(o)
  s.change((x) => moveCorner(x, 'c1', { x: 90, y: 100 }))
  expect(s.get().outline.edge_notes).toEqual({
    'c1|c4': { type: 'rake', review: null },
    'c3|c4': { type: null, review: 'estimated' },
  })
  s.undo()
  expect(s.get().outline.edge_notes).toEqual(o.edge_notes)
})

test('too few corners make no section', () => {
  expect(addSection(one, free([0, 0], [5, 5])).outline).toBe(one)
  const twice = [...free([0, 0], [50, 0])].flatMap((c) => [c, { ...c, snap: findSnap(one, { x: 100, y: 100 }, 1) }])
  expect(addSection(one, twice.slice(1, 2)).id).toBeNull()
})

test('Shift keeps 45° steps from the side before', () => {
  const near = (p: { x: number; y: number }, x: number, y: number) => {
    expect(p.x).toBeCloseTo(x)
    expect(p.y).toBeCloseTo(y)
  }
  near(straighten(null, { x: 0, y: 0 }, { x: 100, y: 7 }), 100, 0)
  near(straighten({ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 104, y: 60 }), 100, 60)
  // The side before runs at 20°, so a right angle to it is at 110°.
  const turn = (20 * Math.PI) / 180
  const from = { x: Math.cos(turn) * 100, y: Math.sin(turn) * 100 }
  const p = straighten({ x: 0, y: 0 }, from, { x: from.x - 20, y: from.y + 50 })
  expect((p.x - from.x) * from.x + (p.y - from.y) * from.y).toBeCloseTo(0)
})

test('letters, places and hits', () => {
  expect(nextLabel([])).toBe('A')
  const many = Array.from({ length: 26 }, (_, i) => ({ label: String.fromCharCode(65 + i) }) as Section)
  expect(nextLabel(many)).toBe('AA')
  const u = [[0, 0], [90, 0], [90, 100], [60, 100], [60, 20], [30, 20], [30, 100], [0, 100]]
    .map(([x, y]) => ({ x: x!, y: y! }))
  expect(contains(u, middleOf(u))).toBe(true)
  expect(sectionAt(gable(), { x: 200, y: 200 })?.label).toBe('B')
  expect(sectionAt(gable(), { x: 20, y: 20 })).toBeNull()
})
