/** Pitch, the direction water runs, and edge types. Plain functions, no React. */
import type { Point } from '../viewer/view.ts'
import { contains, distance, edgeKey, nearestOnLine, pointsOf, type Edge } from './outline.ts'
import type { EdgeNote, EdgeType, Outline, Review, Section } from './types.ts'

export const TYPE_NAMES: Record<EdgeType, string> = {
  ridge: 'Ridge',
  hip: 'Hip',
  valley: 'Valley',
  eave: 'Eave',
  rake: 'Rake',
  high_edge: 'High edge',
  flat_edge: 'Flat edge',
  pitch_break: 'Pitch break',
  wall_flashing: 'Wall flashing',
  step_flashing: 'Step flashing',
}

/** The slope in degrees for a rise per 12. */
export const degreesOf = (pitch12: number) => (Math.atan(pitch12 / 12) * 180) / Math.PI

export type ReadPitch = { ok: true; pitch12: number | null } | { ok: false; message: string }

/** Reads a pitch such as 6, 6.5 or 6/12. Nothing typed means no pitch. */
export function readPitch(text: string): ReadPitch {
  const typed = text.trim().replace(',', '.')
  if (typed === '') return { ok: true, pitch12: null }
  const number = /^(\d+(?:\.\d+)?|\.\d+)(?:\s*\/\s*12)?$/.exec(typed)?.[1]
  if (!number) return { ok: false, message: 'Type the rise per 12, such as 6 or 6.5.' }
  const pitch12 = Number(number)
  return pitch12 <= 100
    ? { ok: true, pitch12 }
    : { ok: false, message: 'This is nearly a wall. Type the rise per 12, such as 6.' }
}

const change = (outline: Outline, id: string, part: Partial<Section>): Outline => ({
  ...outline,
  sections: outline.sections.map((s) => (s.id === id ? { ...s, ...part } : s)),
})

/** A pitch that a person entered. */
export const setPitch = (outline: Outline, id: string, pitch12: number | null): Outline =>
  change(outline, id, { pitch12, pitch_source: pitch12 === null ? null : 'person' })

/** Gives the pitch to the sections that have none. Others keep theirs. */
export const fillPitch = (outline: Outline, pitch12: number): Outline => ({
  ...outline,
  sections: outline.sections.map((s) =>
    s.pitch12 === null ? { ...s, pitch12, pitch_source: 'person' } : s,
  ),
})

/** Water runs toward this side, at a right angle to it. */
export const setLowEdge = (outline: Outline, id: string, low_edge: [string, string]): Outline =>
  change(outline, id, { low_edge, downhill_deg: null })

/** For a section without such a side: 0 is up on the image, 90 is right. */
export const setDownhill = (outline: Outline, id: string, deg: number): Outline =>
  change(outline, id, { low_edge: null, downhill_deg: ((Math.round(deg) % 360) + 360) % 360 })

export const hasDirection = (s: Section) =>
  s.pitch12 === 0 || s.low_edge !== null || s.downhill_deg !== null

export function setNote(
  outline: Outline, key: string, part: Partial<EdgeNote>,
): Outline {
  const note: EdgeNote = { type: null, review: null, ...outline.edge_notes[key], ...part }
  const { [key]: _, ...others } = outline.edge_notes
  return {
    ...outline,
    edge_notes: note.type || note.review ? { ...others, [key]: note } : others,
  }
}

export const setEdgeType = (outline: Outline, key: string, type: EdgeType | null) =>
  setNote(outline, key, { type })
export const setReview = (outline: Outline, key: string, review: Review | null) =>
  setNote(outline, key, { review })

// --- directions -----------------------------------------------------------------------

/** The unit vector that points out of the section at its side from a to b. */
export function outwardOf(points: Point[], a: Point, b: Point): Point {
  const length = distance(a, b) || 1
  const n = { x: (b.y - a.y) / length, y: (a.x - b.x) / length }
  const probe = { x: (a.x + b.x) / 2 + n.x * 0.01, y: (a.y + b.y) / 2 + n.y * 0.01 }
  return contains(points, probe) ? { x: -n.x, y: -n.y } : n
}

/** Where water runs in this section, as a unit vector on the image. */
export function downhillOf(outline: Outline, section: Section): Point | null {
  if (section.downhill_deg !== null) {
    const angle = (section.downhill_deg * Math.PI) / 180
    return { x: Math.sin(angle), y: -Math.cos(angle) }
  }
  const [a, b] = section.low_edge?.map((id) => outline.corners[id]) ?? []
  return a && b ? outwardOf(pointsOf(outline, section), a, b) : null
}

export const angleOf = (d: Point) => ((Math.atan2(d.x, -d.y) * 180) / Math.PI + 360) % 360

const PLACES = ['top', 'top right', 'right', 'bottom right', 'bottom', 'bottom left', 'left', 'top left']

/** "top", "bottom left" and so on, as seen on the image. */
export const placeOf = (d: Point) => PLACES[Math.round(angleOf(d) / 45) % 8]!

export interface Side {
  ends: [string, string]
  a: Point
  b: Point
  place: string
}

export function sidesWithPlaces(outline: Outline, section: Section): Side[] {
  const points = pointsOf(outline, section)
  return section.corners.map((from, i) => {
    const to = section.corners[(i + 1) % section.corners.length]!
    const [a, b] = [outline.corners[from]!, outline.corners[to]!]
    return { ends: [from, to], a, b, place: placeOf(outwardOf(points, a, b)) }
  })
}

export const isLowEdge = (section: Section, side: Side) =>
  section.low_edge !== null && edgeKey(...section.low_edge) === edgeKey(...side.ends)

/** "Top eave of section A", or "Ridge between A and B". */
export function nameOfEdge(outline: Outline, edge: Edge, type: EdgeType | null): string {
  const kind = type ? TYPE_NAMES[type] : 'Edge'
  const sections = edge.sections.flatMap((id) => outline.sections.find((s) => s.id === id) ?? [])
  const [first, second] = sections
  if (!first) return kind
  if (second) return `${kind} between ${sections.map((s) => s.label).join(' and ')}`
  const place = placeOf(outwardOf(pointsOf(outline, first), edge.a, edge.b))
  return `${place[0]!.toUpperCase()}${place.slice(1)} ${kind.toLowerCase()} of section ${first.label}`
}

/** The edge nearest to a point, within reach. */
export function nearestEdge<T extends { a: Point; b: Point }>(
  edges: readonly T[], p: Point, reach: number,
): T | null {
  let best: { edge: T; distance: number } | null = null
  for (const edge of edges) {
    const { distance: far } = nearestOnLine(p, edge.a, edge.b)
    if (far <= reach && far < (best?.distance ?? Infinity)) best = { edge, distance: far }
  }
  return best?.edge ?? null
}
