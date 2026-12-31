import { describe, expect, test } from 'vitest'
import type { Opening, WallSide } from '../api/takeoffs.ts'
import { readOutline } from '../editor/types.ts'
import {
  eavesOf, hangOn, layOut, LONG, PERCENT, placeOfSpout, readNumber, setLevelHeight, shadesOf, SHORT,
  turnOpenings, turnsOf, writeLine, writeNumber,
} from './takeoff.ts'

const section = (id: string, corners: string[]) =>
  ({ id, label: id, corners, pitch12: 6, low_edge: null, downhill_deg: null, pitch_source: null })
/** 10 × 8, longest at the top and the bottom. */
const house = readOutline({
  corners: {
    c1: { x: 0, y: 0 }, c2: { x: 100, y: 0 }, c3: { x: 100, y: 40 }, c4: { x: 0, y: 40 },
    c5: { x: 100, y: 80 }, c6: { x: 0, y: 80 },
  },
  sections: [section('s1', ['c1', 'c2', 'c3', 'c4']), section('s2', ['c4', 'c3', 'c5', 'c6'])],
})

describe('typed numbers', () => {
  const height = { min: 0, max: 1, above: true }
  test('are kept in metres and shown in the units of the project', () => {
    const read = readNumber('6', SHORT.ft, height, true)
    expect(read).toEqual({ ok: true, value: expect.closeTo(0.1524, 6) })
    expect(writeNumber(0.1524, SHORT.ft)).toBe('6')
    expect(readNumber(`8' 6"`, LONG.ft, { min: 0, max: 60 }, false)).toEqual({ ok: true, value: expect.closeTo(2.5908, 6) })
  })
  test('empty is unknown where that is allowed, never zero', () => {
    expect(readNumber(' ', SHORT.ft, height, true)).toEqual({ ok: true, value: null })
    expect(readNumber('', PERCENT, { min: 0, max: 100 }, false).ok).toBe(false)
    expect(writeNumber(null, SHORT.ft)).toBe('')
  })
  test('too much, too little or words say what is expected', () => {
    expect(readNumber('101', PERCENT, { min: 0, max: 100 }, false)).toEqual({ ok: false, message: 'Type a number from 0 to 100.' })
    expect(readNumber('0', SHORT.m, height, true)).toEqual({ ok: false, message: 'Type a number above 0, up to 100.' })
    expect(readNumber('six', SHORT.ft, height, true).ok).toBe(false)
  })
  test('a limit as it is shown can be typed', () => {
    // 12 m are 39.37 ft, shown with two decimals.
    expect(readNumber('39.37', LONG.ft, { min: 0.5, max: 12 }, false).ok).toBe(true)
    expect(readNumber('1.64', LONG.ft, { min: 0.5, max: 12 }, false)).toEqual({ ok: true, value: 0.5 })
  })
})

test('an unavailable value has no number, also when it says zero', () => {
  const line = { key: 'a', label: 'A', how: '', unit: 'm2' as const }
  expect(writeLine({ ...line, value: null, status: 'unavailable' }, 'ft')).toBeNull()
  expect(writeLine({ ...line, value: 0, status: 'unavailable' }, 'ft')).toBeNull()
  expect(writeLine({ ...line, value: 4, unit: 'count', status: 'proposed' }, 'ft')).toBe('4')
})

test('a downspout hangs on the nearest eave, measured from the corner named first', () => {
  const eaves = eavesOf(house, ['c1|c2', 'c5|c6', 'c8|c9'])
  expect(eaves).toHaveLength(2)
  expect(hangOn(eaves, { x: 25, y: 70 })).toEqual({ edge: 'c5|c6', t: 0.75, distance: 10 })
  expect(placeOfSpout(eaves, { edge: 'c5|c6', t: 0.75 })).toEqual({ x: 25, y: 80 })
  expect(placeOfSpout(eaves, { edge: 'c8|c9', t: 0 })).toBeNull()
})

test('corners of a run are turns, not every point', () => {
  expect(turnsOf([[0, 0], [50, 0], [100, 0], [100, 50]], false)).toEqual([{ x: 100, y: 0 }])
  expect(turnsOf([[0, 0], [100, 0], [100, 50], [0, 50], [0, 0]], true)).toHaveLength(4)
})

test('openings stay on their walls when north is told', () => {
  const window: Opening = { side: 'A', width_m: 1, height_m: 1, count: 2 }
  const door: Opening = { side: 'B', width_m: 1, height_m: 2, count: 1 }
  const turned = turnOpenings([window, door], house, null, 90) // north is to the right
  expect(turned.map((o) => o.side)).toEqual(['west', 'north'])
  expect(turnOpenings(turned, house, 90, null).map((o) => o.side)).toEqual(['A', 'B'])
})

test('windows stand above the ground and doors on it', () => {
  const side: WallSide = {
    side: 'A', gross_m2: 30, openings_m2: 0, walls: [{ edge: 'x', x0: 0, x1: 10, bottom: 0, left: 3, right: 3 }],
  }
  const shapes = layOut([{ side: 'A', width_m: 1, height_m: 1, count: 1 }, { side: 'A', width_m: 1, height_m: 2.1, count: 1 },
    { side: 'B', width_m: 1, height_m: 1, count: 1 }], side)
  expect(shapes.map((s) => [s.x, s.y])).toEqual([[2, 0.9], [7, 0]])
})

test('levels: the highest is the lightest, and a typed height replaces the one before', () => {
  const level = (id: number, height_m: number | null) =>
    ({ id, sections: [`s${id}`, `t${id}`], area_m2: 1, height_m, height_from: null })
  expect([...shadesOf([level(1, 3), level(2, 7), level(3, null)])]).toEqual([[2, 0], [1, 1], [3, 2]])
  const typed = setLevelHeight([{ section: 't1', height_m: 3 }, { section: 's2', height_m: 7 }], level(1, 3), 4)
  expect(typed).toEqual([{ section: 's2', height_m: 7 }, { section: 's1', height_m: 4 }])
  expect(setLevelHeight(typed, level(1, 4), null)).toEqual([{ section: 's2', height_m: 7 }])
})
