/** Plain functions that read and change a drawing. No React in here. Every function returns
 * a new outline, or the same one when there is nothing to change. */
import type { Point } from '../viewer/view.ts'
import type { EdgeNote, Outline, Section } from './types.ts'

/** The server splits a side where a corner lies this close to it, in image pixels. */
const ON_LINE_PX = 1.5
const MIN_CORNERS = 3

/** The first free id: r1, r2, … or c1, c2, … */
export function newId(prefix: string, taken: Iterable<string>): string {
  const used = new Set(taken)
  for (let n = used.size + 1; ; n++) if (!used.has(prefix + n)) return prefix + n
}

export const edgeKey = (a: string, b: string) => (a < b ? `${a}|${b}` : `${b}|${a}`)
export const distance = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y)

/** A, B, … Z, AA, AB, … the first letter that is free. */
export function nextLabel(sections: Section[]): string {
  const used = new Set(sections.map((s) => s.label))
  for (let n = 0; ; n++) {
    let label = ''
    for (let rest = n + 1; rest > 0; rest = Math.floor((rest - 1) / 26)) {
      label = String.fromCharCode(65 + ((rest - 1) % 26)) + label
    }
    if (!used.has(label)) return label
  }
}

// --- geometry -------------------------------------------------------------------------

export interface OnLine {
  /** The nearest point of the line from a to b. */
  at: Point
  /** 0 at a, 1 at b. */
  t: number
  distance: number
}

export function nearestOnLine(p: Point, a: Point, b: Point): OnLine {
  const [dx, dy] = [b.x - a.x, b.y - a.y]
  const length2 = dx * dx + dy * dy
  const t = length2 === 0 ? 0 : ((p.x - a.x) * dx + (p.y - a.y) * dy) / length2
  const inside = Math.min(Math.max(t, 0), 1)
  const at = { x: a.x + inside * dx, y: a.y + inside * dy }
  return { at, t: inside, distance: distance(p, at) }
}

export const pointsOf = (outline: Outline, section: Section): Point[] =>
  section.corners.flatMap((id) => outline.corners[id] ?? [])

export function signedArea(points: Point[]): number {
  return points.reduce((sum, p, i) => {
    const q = points[(i + 1) % points.length]!
    return sum + (p.x * q.y - q.x * p.y) / 2
  }, 0)
}

export function contains(points: Point[], p: Point): boolean {
  let inside = false
  points.forEach((a, i) => {
    const b = points[(i + 1) % points.length]!
    if (a.y > p.y !== b.y > p.y && p.x < ((b.x - a.x) * (p.y - a.y)) / (b.y - a.y) + a.x) {
      inside = !inside
    }
  })
  return inside
}

/** A place well inside a section, for its letter. */
export function middleOf(points: Point[]): Point {
  const area = signedArea(points)
  const mean = {
    x: points.reduce((s, p) => s + p.x, 0) / points.length,
    y: points.reduce((s, p) => s + p.y, 0) / points.length,
  }
  if (Math.abs(area) < 1e-9) return mean
  const centre = points.reduce(
    (sum, p, i) => {
      const q = points[(i + 1) % points.length]!
      const part = (p.x * q.y - q.x * p.y) / (6 * area)
      return { x: sum.x + (p.x + q.x) * part, y: sum.y + (p.y + q.y) * part }
    },
    { x: 0, y: 0 },
  )
  if (contains(points, centre)) return centre
  // An L or U shape: take the widest place on a few level lines.
  const ys = points.map((p) => p.y)
  const [top, bottom] = [Math.min(...ys), Math.max(...ys)]
  let best = { width: 0, at: mean }
  for (let i = 1; i < 10; i++) {
    const y = top + ((bottom - top) * i) / 10
    const xs = points
      .flatMap((a, k) => {
        const b = points[(k + 1) % points.length]!
        return a.y > y !== b.y > y ? [a.x + ((y - a.y) * (b.x - a.x)) / (b.y - a.y)] : []
      })
      .sort((a, b) => a - b)
    for (let k = 0; k + 1 < xs.length; k += 2) {
      const width = xs[k + 1]! - xs[k]!
      if (width > best.width) best = { width, at: { x: (xs[k]! + xs[k + 1]!) / 2, y } }
    }
  }
  return best.at
}

/** The section at a point; the smallest one where several overlap. */
export function sectionAt(outline: Outline, p: Point): Section | null {
  return (
    outline.sections
      .map((s) => ({ s, points: pointsOf(outline, s) }))
      .filter(({ points }) => contains(points, p))
      .sort((a, b) => Math.abs(signedArea(a.points)) - Math.abs(signedArea(b.points)))[0]?.s ?? null
  )
}

const sidesOf = (section: Section): [string, string][] =>
  section.corners.map((a, i) => [a, section.corners[(i + 1) % section.corners.length]!])

export interface Edge {
  key: string
  /** Corner ids, in the order of the first section that uses the edge. */
  from: string
  to: string
  a: Point
  b: Point
  sections: string[]
}

/** An outline never changes in place, so its edges are worked out once. Several parts of a
 * page ask for them at every step of a drag. */
const known = new WeakMap<Outline, readonly Edge[]>()

/** Every side of every section, split where another corner lies on it, like the server. */
export function edgesOf(outline: Outline): readonly Edge[] {
  let edges = known.get(outline)
  if (!edges) known.set(outline, (edges = findEdges(outline)))
  return edges
}

function findEdges(outline: Outline): Edge[] {
  const used = [...new Set(outline.sections.flatMap((s) => s.corners))]
    .flatMap((id) => (outline.corners[id] ? [{ id, p: outline.corners[id] }] : []))
  const edges = new Map<string, Edge>()
  for (const section of outline.sections) {
    for (const [from, to] of sidesOf(section)) {
      const [a, b] = [outline.corners[from], outline.corners[to]]
      if (!a || !b) continue
      // Most corners are nowhere near: with 200 sections this saves nearly all of the work.
      const [left, right] = [Math.min(a.x, b.x) - ON_LINE_PX, Math.max(a.x, b.x) + ON_LINE_PX]
      const [top, bottom] = [Math.min(a.y, b.y) - ON_LINE_PX, Math.max(a.y, b.y) + ON_LINE_PX]
      const inner = used
        .filter(({ id, p }) =>
          p.x >= left && p.x <= right && p.y >= top && p.y <= bottom && id !== from && id !== to)
        .map(({ id, p }) => ({ id, ...nearestOnLine(p, a, b) }))
        .filter((c) => c.t > 0 && c.t < 1 && c.distance <= ON_LINE_PX)
        .sort((c, d) => c.t - d.t)
      const chain = [from, ...inner.map((c) => c.id), to]
      for (let i = 0; i + 1 < chain.length; i++) {
        const [p, q] = [chain[i]!, chain[i + 1]!]
        const key = edgeKey(p, q)
        const edge = edges.get(key)
        if (!edge) {
          edges.set(key, {
            key, from: p, to: q,
            a: outline.corners[p]!, b: outline.corners[q]!, sections: [section.id],
          })
        } else if (!edge.sections.includes(section.id)) edge.sections.push(section.id)
      }
    }
  }
  return [...edges.values()]
}

// --- snapping -------------------------------------------------------------------------

export type Snap =
  | { kind: 'corner'; id: string; at: Point }
  | { kind: 'edge'; at: Point }

/** What a corner placed at `p` would join: a corner first, otherwise a side. `without` is
 * the corner that is being moved. */
export function findSnap(
  outline: Outline, p: Point, radius: number, without: string | null = null,
): Snap | null {
  let best: { snap: Snap; distance: number } | null = null
  const used = new Set(outline.sections.flatMap((s) => s.corners))
  for (const id of used) {
    const at = outline.corners[id]
    if (!at || id === without) continue
    const far = distance(p, at)
    if (far <= radius && far < (best?.distance ?? Infinity)) {
      best = { snap: { kind: 'corner', id, at }, distance: far }
    }
  }
  if (best) return best.snap
  for (const section of outline.sections) {
    for (const [from, to] of sidesOf(section)) {
      if (from === without || to === without) continue
      const [a, b] = [outline.corners[from]!, outline.corners[to]!]
      if (p.x < Math.min(a.x, b.x) - radius || p.x > Math.max(a.x, b.x) + radius) continue
      if (p.y < Math.min(a.y, b.y) - radius || p.y > Math.max(a.y, b.y) + radius) continue
      const near = nearestOnLine(p, a, b)
      if (near.distance <= radius && near.distance < (best?.distance ?? Infinity)) {
        best = { snap: { kind: 'edge', at: near.at }, distance: near.distance }
      }
    }
  }
  return best?.snap ?? null
}

/** Moves `p` so that the side from `from` runs at a 45° step to the side before it. */
export function straighten(before: Point | null, from: Point, p: Point): Point {
  const base = before ? Math.atan2(from.y - before.y, from.x - before.x) : 0
  const step = Math.PI / 4
  const wanted = Math.atan2(p.y - from.y, p.x - from.x) - base
  const angle = base + Math.round(wanted / step) * step
  const [ux, uy] = [Math.cos(angle), Math.sin(angle)]
  const along = (p.x - from.x) * ux + (p.y - from.y) * uy
  return { x: from.x + along * ux, y: from.y + along * uy }
}

// --- helpers for changes --------------------------------------------------------------

/** Removes corners that no section uses, and notes on edges between missing corners. */
function tidy(outline: Outline): Outline {
  const used = new Set(outline.sections.flatMap((s) => s.corners))
  const keep = <T>(all: Record<string, T>, test: (key: string) => boolean) =>
    Object.fromEntries(Object.entries(all).filter(([key]) => test(key)))
  return {
    ...outline,
    corners: keep(outline.corners, (id) => used.has(id)),
    edge_notes: keep(outline.edge_notes, (key) => key.split('|').every((id) => used.has(id))),
  }
}

const touches = (key: string, corner: string) => key.split('|').includes(corner)

/** Decisions about edges at a corner were about its old place. Types stay. */
export function clearReviews(
  notes: Record<string, EdgeNote>, concerned: (key: string) => boolean,
): Record<string, EdgeNote> {
  const next: Record<string, EdgeNote> = {}
  for (const [key, note] of Object.entries(notes)) {
    if (!concerned(key)) next[key] = note
    else if (note.type) next[key] = { type: note.type, review: null }
  }
  return next
}

/** Puts a corner into every side that passes under `at`, except in sections that already
 * have it. The line stays where it is, so types and decisions go to both halves. */
function insertOnSides(outline: Outline, id: string, at: Point): Outline {
  const notes = { ...outline.edge_notes }
  const sections = outline.sections.map((section) => {
    if (section.corners.includes(id)) return section
    let next = section
    for (const [from, to] of sidesOf(section)) {
      const [a, b] = [outline.corners[from]!, outline.corners[to]!]
      const near = nearestOnLine(at, a, b)
      if (near.distance > ON_LINE_PX || near.t <= 0 || near.t >= 1) continue
      const corners = [...next.corners]
      corners.splice(corners.indexOf(from) + 1, 0, id)
      const isLow = next.low_edge && edgeKey(...next.low_edge) === edgeKey(from, to)
      const longer: [string, string] = near.t >= 0.5 ? [from, id] : [id, to]
      next = { ...next, corners, low_edge: isLow ? longer : next.low_edge }
      const note = notes[edgeKey(from, to)]
      if (note) {
        delete notes[edgeKey(from, to)]
        notes[edgeKey(from, id)] = note
        notes[edgeKey(id, to)] = note
      }
      break // one place in a section is enough
    }
    return next
  })
  return { ...outline, corners: { ...outline.corners, [id]: at }, sections, edge_notes: notes }
}

// --- changes --------------------------------------------------------------------------

/** Adds a corner on a side, in every section that uses the side. */
export function splitSide(outline: Outline, at: Point): { outline: Outline; id: string } {
  const id = newId('c', Object.keys(outline.corners))
  return { outline: insertOnSides(outline, id, at), id }
}

/** A corner of a section that is being drawn. */
export interface NewCorner {
  at: Point
  /** The corner or side it joins. */
  snap: Snap | null
}

/** Adds the drawn section. The same outline comes back when it has too few corners. */
export function addSection(
  outline: Outline, drawn: NewCorner[],
): { outline: Outline; id: string | null } {
  let next = outline
  const corners: string[] = []
  for (const { at, snap } of drawn) {
    let id: string
    if (snap?.kind === 'corner' && next.corners[snap.id]) id = snap.id
    else if (snap?.kind === 'edge') {
      // Two corners of this section may join the same new place on a side.
      const same = Object.keys(next.corners).find((c) => distance(next.corners[c]!, at) < 1e-6)
      if (same) id = same
      else ({ outline: next, id } = splitSide(next, at))
    } else {
      id = newId('c', Object.keys(next.corners))
      next = { ...next, corners: { ...next.corners, [id]: at } }
    }
    if (!corners.includes(id)) corners.push(id)
  }
  if (corners.length < MIN_CORNERS) return { outline, id: null }
  const id = newId('s', outline.sections.map((s) => s.id))
  const section: Section = {
    id, label: nextLabel(outline.sections), corners,
    pitch12: null, low_edge: null, downhill_deg: null, pitch_source: null,
  }
  return { outline: tidy({ ...next, sections: [...next.sections, section] }), id }
}

/** Moves a corner. Every section that uses it follows. */
export function moveCorner(outline: Outline, id: string, to: Point): Outline {
  const from = outline.corners[id]
  if (!from || (from.x === to.x && from.y === to.y)) return outline
  return {
    ...outline,
    corners: { ...outline.corners, [id]: to },
    edge_notes: clearReviews(outline.edge_notes, (key) => touches(key, id)),
  }
}

/** Takes corners out of the sections; a section with fewer than three goes too. */
function withSections(outline: Outline, change: (s: Section) => Section): Outline {
  const sections = outline.sections
    .map(change)
    .filter((s) => new Set(s.corners).size >= MIN_CORNERS)
  return tidy({ ...outline, sections })
}

/** Makes two corners one: `id` goes, everything that used it uses `into`. */
export function joinCorners(outline: Outline, id: string, into: string): Outline {
  if (id === into || !outline.corners[id] || !outline.corners[into]) return outline
  const apart = outline.sections.some(
    (s) =>
      s.corners.includes(id) && s.corners.includes(into) &&
      !sidesOf(s).some(([a, b]) => edgeKey(a, b) === edgeKey(id, into)),
  )
  if (apart) return outline // it would pinch that section into two
  const swap = (c: string) => (c === id ? into : c)
  const notes: Record<string, EdgeNote> = {}
  for (const [key, note] of Object.entries(clearReviews(outline.edge_notes, (k) => touches(k, id)))) {
    const [a, b] = key.split('|').map(swap) as [string, string]
    if (a !== b) notes[edgeKey(a, b)] ??= note
  }
  return withSections({ ...outline, edge_notes: notes }, (s) => {
    if (!s.corners.includes(id)) return s
    const corners = s.corners.map(swap).filter((c, i, all) => c !== all[(i + 1) % all.length])
    const low = s.low_edge && ([swap(s.low_edge[0]), swap(s.low_edge[1])] as [string, string])
    return { ...s, corners, low_edge: low && low[0] !== low[1] ? low : null }
  })
}

/** Ends the drag of a corner: on another corner they join, on a side it becomes part of
 * the sections along that side. */
export function dropCorner(outline: Outline, id: string, snap: Snap | null): Outline {
  if (!snap) return outline
  if (snap.kind === 'corner') return joinCorners(outline, id, snap.id)
  return insertOnSides(moveCorner(outline, id, snap.at), id, snap.at)
}

export function deleteCorner(outline: Outline, id: string): Outline {
  if (!outline.corners[id]) return outline
  return withSections(outline, (s) => {
    const i = s.corners.indexOf(id)
    if (i < 0) return s
    const before = s.corners.at(i - 1)!
    const after = s.corners[(i + 1) % s.corners.length]!
    const low = s.low_edge?.includes(id) ? ([before, after] as [string, string]) : s.low_edge
    return { ...s, corners: s.corners.filter((c) => c !== id), low_edge: low }
  })
}

export const deleteSection = (outline: Outline, id: string): Outline =>
  tidy({ ...outline, sections: outline.sections.filter((s) => s.id !== id) })
