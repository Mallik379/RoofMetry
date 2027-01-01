/** Unclear edges and hidden corners (UI-7). Plain functions, no React. */
import type { Point, Size } from '../viewer/view.ts'
import { distance, edgeKey, edgesOf, joinCorners, moveCorner, type Edge } from './outline.ts'
import { setReview } from './slopes.ts'
import type { EdgeResult, Outline, Result } from './types.ts'

/** Lines closer than this to parallel give no useful crossing. */
const MIN_ANGLE_DEG = 10

/** The edges the check flagged and nobody has decided about, longest first. A decision made
 * a moment ago counts already, before the server has answered. */
export function openEdges(outline: Outline, result: Result | null): EdgeResult[] {
  const drawn = new Set(edgesOf(outline).map((e) => e.key))
  return (result?.edges ?? [])
    .filter((e) => e.unclear && drawn.has(e.key) && !outline.edge_notes[e.key]?.review)
    .sort((a, b) => distance(b.a, b.b) - distance(a.a, a.b))
}

/** Marks every edge that still needs a decision as estimated. Decisions made before stay. */
export function estimateOpen(outline: Outline, result: Result | null): Outline {
  return openEdges(outline, result).reduce((o, e) => setReview(o, e.key, 'estimated'), outline)
}

export const WHY: Record<'shadow' | 'no_clear_line', string> = {
  shadow: 'This edge is in deep shadow.',
  no_clear_line: 'No clear line is visible here. A tree may be covering it.',
}

export type HiddenCorner =
  | { ok: true; at: Point; keep: string; drop: string | null }
  | { ok: false; message: string }

const no = (message: string): HiddenCorner => ({ ok: false, message })

/** Where the lines of two edges meet, and which corner goes there: the one the person
 * chose, or the two ends beside the hidden part, which become one. */
export function findHiddenCorner(
  outline: Outline, first: Edge, second: Edge, image: Size, chosen: string | null = null,
): HiddenCorner {
  const d1 = { x: first.b.x - first.a.x, y: first.b.y - first.a.y }
  const d2 = { x: second.b.x - second.a.x, y: second.b.y - second.a.y }
  const cross = d1.x * d2.y - d1.y * d2.x
  const sine = Math.abs(cross) / (Math.hypot(d1.x, d1.y) * Math.hypot(d2.x, d2.y) || 1)
  if (sine < Math.sin((MIN_ANGLE_DEG * Math.PI) / 180)) {
    return no('These two edges run almost the same way, so their lines do not meet at a clear point. Pick two others.')
  }
  const t = ((second.a.x - first.a.x) * d2.y - (second.a.y - first.a.y) * d2.x) / cross
  const at = { x: first.a.x + t * d1.x, y: first.a.y + t * d1.y }
  if (at.x < 0 || at.y < 0 || at.x > image.width || at.y > image.height) {
    return no('The lines of these edges meet outside the image. Pick two others.')
  }
  if (chosen) return { ok: true, at, keep: chosen, drop: null }

  const nearer = (e: Edge) => (distance(e.a, at) <= distance(e.b, at) ? e.from : e.to)
  const [keep, drop] = [nearer(first), nearer(second)]
  if (keep === drop) {
    return no('These two edges meet at a corner already. Pick the visible edges on both sides of the hidden part, or click the corner that should move first.')
  }
  if (!edgesOf(outline).some((e) => e.key === edgeKey(keep, drop))) {
    return no('These two edges do not lie beside the same hidden part. Click the corner that should move first, then pick the two edges.')
  }
  if (joinCorners(outline, drop, keep).sections.length < outline.sections.length) {
    return no('One corner there would leave nothing of a section. Pick two others.')
  }
  return { ok: true, at, keep, drop }
}

/** Puts the corner there and marks every edge that ends in it as estimated. */
export function placeHiddenCorner(
  outline: Outline, { at, keep, drop }: { at: Point; keep: string; drop: string | null },
): Outline {
  const joined = drop ? joinCorners(outline, drop, keep) : outline
  const moved = moveCorner(joined, keep, at)
  return edgesOf(moved)
    .filter((e) => e.from === keep || e.to === keep)
    .reduce((o, e) => setReview(o, e.key, 'estimated'), moved)
}
