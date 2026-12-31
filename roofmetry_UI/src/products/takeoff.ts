/** Plain functions for gutters, fascia, siding and commercial roofs. No React in here. */
import type {
  CommercialOptions, Downspout, Level, Opening, TakeoffLine, WallSide,
} from '../api/takeoffs.ts'
import { readLength } from '../editor/lengths.ts'
import { distance, edgesOf, nearestOnLine, pointsOf } from '../editor/outline.ts'
import { angleOf, outwardOf } from '../editor/slopes.ts'
import type { Outline } from '../editor/types.ts'
import { formatArea, formatLength, M_PER_FT, type Units } from '../units.ts'
import type { Point } from '../viewer/view.ts'

export const STATUS_WORDS: Record<TakeoffLine['status'], string> = {
  calculated: 'Calculated',
  proposed: 'Proposed',
  estimated: 'Estimated',
  unavailable: 'Not available',
}

export function writeLine({ value, unit, status }: TakeoffLine, units: Units): string | null {
  if (value === null || status === 'unavailable') return null
  if (unit === 'm') return formatLength(value, units)
  if (unit === 'm2') return formatArea(value, units)
  return unit === 'pct' ? `${Number(value.toFixed(1))}%` : value.toLocaleString('en-US')
}

// --- typed numbers --------------------------------------------------------------------

/** What is shown beside a field, and how much one of it is in the unit that is stored. */
export interface FieldUnit {
  name: string
  size: number
}

export const LONG: Record<Units, FieldUnit> = {
  ft: { name: 'ft', size: M_PER_FT },
  m: { name: 'm', size: 1 },
}
export const SHORT: Record<Units, FieldUnit> = {
  ft: { name: 'in', size: M_PER_FT / 12 },
  m: { name: 'cm', size: 0.01 },
}
export const PERCENT: FieldUnit = { name: '%', size: 1 }
/** Rain is stored in inches per hour, the distance of downspouts in feet. */
export const RAIN: Record<Units, FieldUnit> = {
  ft: { name: 'in/hr', size: 1 },
  m: { name: 'mm/hr', size: 1 / 25.4 },
}
export const APART: Record<Units, FieldUnit> = {
  ft: { name: 'ft', size: 1 },
  m: { name: 'm', size: 1 / M_PER_FT },
}

/** The limits are those of the server, in the unit that is stored. */
export interface Range {
  min: number
  max: number
  /** The least value itself is too little: a height of 0 is no height. */
  above?: boolean
}

export type ReadNumber = { ok: true; value: number | null } | { ok: false; message: string }

const short = (value: number) => String(Number(value.toFixed(2)))

export const writeNumber = (value: number | null, unit: FieldUnit) =>
  value === null ? '' : short(value / unit.size)

/** Reads a typed number. An empty field is null where that is allowed. */
export function readNumber(text: string, unit: FieldUnit, range: Range, optional: boolean): ReadNumber {
  const { min, max, above } = range
  const words = above
    ? `Type a number above ${short(min / unit.size)}, up to ${short(max / unit.size)}.`
    : `Type a number from ${short(min / unit.size)} to ${short(max / unit.size)}.`
  const wrong = { ok: false, message: words } as const
  const typed = text.trim()
  if (typed === '') return optional ? { ok: true, value: null } : wrong
  let value: number
  if (/^(\d+(\.\d+)?|\.\d+)$/.test(typed)) value = Number(typed) * unit.size
  else {
    const read = unit === LONG.ft ? readLength(typed, 'ft') : null
    if (!read?.ok) return wrong
    value = read.m
  }
  // A limit shown with two decimals may be a hair beyond the real one.
  const near = 0.005 * unit.size
  if (value < min - near || value > max + near || (above && value <= min)) return wrong
  return { ok: true, value: Math.min(Math.max(value, min), max) }
}

// --- gutters --------------------------------------------------------------------------

export interface Eave {
  key: string
  /** `a` is the corner named first in the key. */
  a: Point
  b: Point
}

/** Borders by their keys, with the places of their corners. Those that are gone are left out. */
export const eavesOf = (outline: Outline, keys: string[]): Eave[] =>
  keys.flatMap((key) => {
    const [a, b] = key.split('|').map((id) => outline.corners[id])
    return a && b ? [{ key, a, b }] : []
  })

/** The place on the gutters nearest to a point. */
export function hangOn(eaves: Eave[], p: Point): (Downspout & { distance: number }) | null {
  let best: (Downspout & { distance: number }) | null = null
  for (const { key, a, b } of eaves) {
    const near = nearestOnLine(p, a, b)
    if (!best || near.distance < best.distance) best = { edge: key, t: near.t, distance: near.distance }
  }
  return best
}

export function placeOfSpout(eaves: Eave[], { edge, t }: Downspout): Point | null {
  const eave = eaves.find((e) => e.key === edge)
  return eave
    ? { x: eave.a.x + (eave.b.x - eave.a.x) * t, y: eave.a.y + (eave.b.y - eave.a.y) * t }
    : null
}

/** Corners of a run: where it turns by more than 15 degrees, as the server counts them. */
export function turnsOf(points: [number, number][], closed: boolean): Point[] {
  const at = points.map(([x, y]) => ({ x, y }))
  // The first point of a closed run stands at its end again.
  const loop = closed ? [...at, at[1]!] : at
  return loop.slice(1, -1).filter((p, i) => {
    const [from, to] = [loop[i]!, loop[i + 2]!]
    const [u, v] = [{ x: p.x - from.x, y: p.y - from.y }, { x: to.x - p.x, y: to.y - p.y }]
    const turn = Math.atan2(u.x * v.y - u.y * v.x, u.x * v.x + u.y * v.y)
    return Math.abs((turn * 180) / Math.PI) > 15
  })
}

// --- siding ---------------------------------------------------------------------------

const COMPASS = ['north', 'east', 'south', 'west']
const LETTERS = ['A', 'B', 'C', 'D']

export const nameOfSide = (side: string) =>
  side.length === 1 ? `Side ${side}` : side[0]!.toUpperCase() + side.slice(1)

/** What the server calls the side of every outer border; see `siding_takeoff`. */
function sideNames(outline: Outline, north: number | null): Map<string, string> {
  const outer = edgesOf(outline).flatMap((edge) => {
    const section = outline.sections.find((s) => s.id === edge.sections[0])
    if (edge.sections.length !== 1 || !section) return []
    const faces = angleOf(outwardOf(pointsOf(outline, section), edge.a, edge.b))
    return [{ key: edge.key, faces, length: distance(edge.a, edge.b) }]
  })
  if (outer.length === 0) return new Map()
  const longest = outer.reduce((best, w) => (w.length > best.length ? w : best))
  const lean = longest.faces % 90
  const zero = north ?? (lean > 45 ? lean - 90 : lean)
  const names = north === null ? LETTERS : COMPASS
  return new Map(outer.map((w) => {
    const turned = (((w.faces - zero) % 360) + 360) % 360
    return [w.key, names[Math.round(turned / 90) % 4]!]
  }))
}

/** Another answer to "which way is north" gives the walls other names. The openings stay on
 * their walls. */
export function turnOpenings(
  openings: Opening[], outline: Outline, before: number | null, now: number | null,
): Opening[] {
  const [old, next] = [sideNames(outline, before), sideNames(outline, now)]
  const length = new Map(edgesOf(outline).map((e) => [e.key, distance(e.a, e.b)]))
  return openings.map((o) => {
    // The longest wall of the side says where the side went.
    const [wall] = [...old].filter(([, side]) => side === o.side)
      .sort(([a], [b]) => length.get(b)! - length.get(a)!)
    return wall ? { ...o, side: next.get(wall[0])! } : o
  })
}

export interface Shape {
  x: number
  y: number
  width: number
  height: number
}

const DOOR_M = 1.9
const SILL_M = 0.9

/** Openings side by side along a wall. Where they really are is not known. */
export function layOut(openings: Opening[], side: WallSide): Shape[] {
  const all = openings.filter((o) => o.side === side.side).flatMap((o) =>
    // Nobody can see more than this many in a small drawing.
    Array.from({ length: Math.min(o.count, 40) }, () => o),
  )
  const width = Math.max(...side.walls.map((w) => w.x1))
  return all.map((o, i) => {
    const middle = (width * (i + 0.5)) / all.length
    const wall = side.walls.find((w) => middle >= w.x0 && middle <= w.x1)
    const bottom = wall?.bottom ?? 0
    const room = wall ? Math.min(wall.left, wall.right) - bottom : o.height_m
    const sill = o.height_m >= DOOR_M ? 0 : Math.max(Math.min(SILL_M, room - o.height_m), 0)
    return { x: middle - o.width_m / 2, y: bottom + sill, width: o.width_m, height: o.height_m }
  })
}

// --- commercial -----------------------------------------------------------------------

/** From dark to light: the highest level is the lightest. Levels without a height come last. */
export function shadesOf(levels: Level[]): Map<number, number> {
  const order = [...levels].sort((a, b) => (b.height_m ?? -1) - (a.height_m ?? -1) || a.id - b.id)
  return new Map(order.map((level, i) => [level.id, Math.min(i, 4)]))
}

/** Sets or clears the typed height of a level; it hangs on any one of its sections. */
export function setLevelHeight(
  heights: CommercialOptions['level_heights'], level: Level, height: number | null,
): CommercialOptions['level_heights'] {
  const others = heights.filter((h) => !level.sections.includes(h.section))
  return height === null ? others : [...others, { section: level.sections[0]!, height_m: height }]
}
