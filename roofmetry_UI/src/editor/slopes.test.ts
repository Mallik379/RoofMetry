import { expect, test } from 'vitest'
import { edgesOf } from './outline.ts'
import {
  angleOf, degreesOf, downhillOf, fillPitch, nameOfEdge, nearestEdge, readPitch, setDownhill,
  setEdgeType, setLowEdge, setPitch, setReview, sidesWithPlaces,
} from './slopes.ts'
import { EMPTY_OUTLINE, type Outline, type Section } from './types.ts'

const section = (id: string, label: string, corners: string[]): Section => ({
  id, label, corners, pitch12: null, low_edge: null, downhill_deg: null, pitch_source: null,
})
const gable: Outline = {
  ...EMPTY_OUTLINE,
  corners: {
    c1: { x: 100, y: 100 }, c2: { x: 300, y: 100 }, c3: { x: 300, y: 180 },
    c4: { x: 100, y: 180 }, c5: { x: 300, y: 260 }, c6: { x: 100, y: 260 },
  },
  sections: [section('s1', 'A', ['c1', 'c2', 'c3', 'c4']), section('s2', 'B', ['c4', 'c3', 'c5', 'c6'])],
}

test('reads a pitch', () => {
  expect(readPitch('6')).toEqual({ ok: true, pitch12: 6 })
  expect(readPitch(' 6.5/12 ')).toEqual({ ok: true, pitch12: 6.5 })
  expect(readPitch('0')).toEqual({ ok: true, pitch12: 0 })
  expect(readPitch('')).toEqual({ ok: true, pitch12: null })
  for (const wrong of ['six', '-3', '6/10', '1000', '6 7']) expect(readPitch(wrong).ok).toBe(false)
  expect(degreesOf(6)).toBeCloseTo(26.565, 3)
  expect(degreesOf(12)).toBeCloseTo(45)
})

test('a pitch goes only to sections without one, and says who set it', () => {
  const o = fillPitch(setPitch(gable, 's1', 4), 7)
  expect(o.sections.map((s) => [s.pitch12, s.pitch_source])).toEqual([[4, 'person'], [7, 'person']])
  expect(setPitch(o, 's1', null).sections[0]).toMatchObject({ pitch12: null, pitch_source: null })
})

test('a low side and a turned arrow exclude each other', () => {
  const low = setLowEdge(gable, 's1', ['c1', 'c2'])
  expect(downhillOf(low, low.sections[0]!)).toMatchObject({ y: -1 })
  const turned = setDownhill(low, 's1', -90)
  expect(turned.sections[0]).toMatchObject({ low_edge: null, downhill_deg: 270 })
  expect(downhillOf(turned, turned.sections[0]!)!.x).toBeCloseTo(-1)
  expect(setLowEdge(turned, 's1', ['c1', 'c2']).sections[0]!.downhill_deg).toBeNull()
  expect(angleOf({ x: 1, y: 0 })).toBe(90)
  expect(downhillOf(gable, gable.sections[0]!)).toBeNull()
})

test('water runs out of the section whichever way it was drawn', () => {
  const reverse = { ...gable, sections: gable.sections.map((s) => ({ ...s, corners: [...s.corners].reverse() })) }
  for (const o of [gable, reverse]) {
    const low = setLowEdge(o, 's2', ['c5', 'c6'])
    expect(downhillOf(low, low.sections[1]!)!.y).toBeCloseTo(1)
    expect(sidesWithPlaces(o, o.sections[0]!).map((s) => s.place).sort())
      .toEqual(['bottom', 'left', 'right', 'top'])
  }
})

test('notes hold a type and a decision, and go when both are empty', () => {
  const both = setReview(setEdgeType(gable, 'c1|c2', 'rake'), 'c1|c2', 'estimated')
  expect(both.edge_notes).toEqual({ 'c1|c2': { type: 'rake', review: 'estimated' } })
  expect(setReview(setEdgeType(both, 'c1|c2', null), 'c1|c2', null).edge_notes).toEqual({})
})

test('names of edges in plain words', () => {
  const edges = edgesOf(gable)
  const named = (key: string, type: 'eave' | 'ridge' | null) =>
    nameOfEdge(gable, edges.find((e) => e.key === key)!, type)
  expect(named('c1|c2', 'eave')).toBe('Top eave of section A')
  expect(named('c3|c4', 'ridge')).toBe('Ridge between A and B')
  expect(named('c5|c6', null)).toBe('Bottom edge of section B')
  expect(nearestEdge(edges, { x: 200, y: 105 }, 8)?.key).toBe('c1|c2')
  expect(nearestEdge(edges, { x: 200, y: 130 }, 8)).toBeNull()
})
