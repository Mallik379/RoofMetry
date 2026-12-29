/** Changes to a whole roof or a whole section (UI-12). Plain functions, no React. */
import type { Point, Size } from '../viewer/view.ts'
import {
  clearReviews, contains, edgeKey, nearestOnLine, newId, nextLabel, pointsOf, splitSide, type Snap,
} from './outline.ts'
import type { Outline, Section } from './types.ts'

/** Puts the roof `dx`, `dy` beside the place in `from`, but never outside the image. The
 * shape stays the same. Decisions about edges were about the old place. */
export function moveRoof(
  outline: Outline, from: Outline['corners'], dx: number, dy: number, image: Size,
): Outline {
  const points = Object.values(from)
  if (points.length === 0) return outline
  const limit = (d: number, values: number[], size: number) =>
    Math.min(Math.max(d, -Math.min(...values)), size - Math.max(...values))
  const x = limit(dx, points.map((p) => p.x), image.width)
  const y = limit(dy, points.map((p) => p.y), image.height)
  const corners = Object.fromEntries(
    Object.entries(from).map(([id, p]) => [id, { x: p.x + x, y: p.y + y }]),
  )
  const same = Object.entries(corners).every(
    ([id, p]) => outline.corners[id]?.x === p.x && outline.corners[id]?.y === p.y,
  )
  if (same) return outline
  return { ...outline, corners, edge_notes: clearReviews(outline.edge_notes, () => true) }
}

const CHECKS = 20

/** Does the straight line between two corners of a section run through its inside? */
function runsInside(outline: Outline, section: Section, a: Point, b: Point): boolean {
  const ring = pointsOf(outline, section)
  return Array.from({ length: CHECKS - 1 }, (_, i) => (i + 1) / CHECKS).every((t) => {
    const p = { x: a.x + t * (b.x - a.x), y: a.y + t * (b.y - a.y) }
    // A line along the border divides nothing.
    const onBorder = ring.some(
      (c, i) => nearestOnLine(p, c, ring[(i + 1) % ring.length]!).distance < 0.01,
    )
    return !onBorder && contains(ring, p)
  })
}

export type Split = { ok: true; outline: Outline; label: string } | { ok: false; message: string }

/** Divides a section along the line between two places on its border. */
export function splitSection(outline: Outline, from: Snap, to: Snap): Split {
  let next = outline
  const cornerAt = (snap: Snap): string => {
    if (snap.kind === 'corner') return snap.id
    const split = splitSide(next, snap.at)
    next = split.outline
    return split.id
  }
  const [a, b] = [cornerAt(from), cornerAt(to)]
  const both = next.sections.filter((s) => s.corners.includes(a) && s.corners.includes(b))
  if (a === b || both.length === 0) {
    return { ok: false, message: 'Click two different places on the border of the same section.' }
  }
  const section = both.find((s) => runsInside(next, s, next.corners[a]!, next.corners[b]!))
  if (!section) {
    return { ok: false, message: 'The line between these two places does not run through the section.' }
  }
  const [i, j] = [section.corners.indexOf(a), section.corners.indexOf(b)].sort((m, n) => m - n)
  const rings = [
    section.corners.slice(i, j! + 1),
    [...section.corners.slice(j), ...section.corners.slice(0, i! + 1)],
  ]
  const label = nextLabel(next.sections)
  const halves = rings.map((corners, n): Section => {
    const sides = corners.map((c, k) => edgeKey(c, corners[(k + 1) % corners.length]!))
    const keepsLow = section.low_edge && sides.includes(edgeKey(...section.low_edge))
    return {
      ...section,
      ...(n === 1 && { id: newId('s', next.sections.map((s) => s.id)), label }),
      corners,
      low_edge: keepsLow ? section.low_edge : null,
    }
  })
  return {
    ok: true,
    label,
    outline: { ...next, sections: next.sections.flatMap((s) => (s === section ? halves : [s])) },
  }
}
