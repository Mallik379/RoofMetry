/** Suggestions of the second look (UI-30). Plain functions, no React. */
import type { Doubt } from '../api/secondLook.ts'
import { distance, moveCorner, type Edge } from './outline.ts'
import type { Outline } from './types.ts'

type Line = NonNullable<Doubt['line']>

/** The server keeps one decimal of a pixel. */
const SAME_PX = 0.5

/** Which end of the suggestion belongs to which corner of the edge: the nearer way round. */
function ends(edge: Edge, line: Line): [Line['a'], Line['b']] {
  const straight = distance(line.a, edge.a) + distance(line.b, edge.b)
  const turned = distance(line.b, edge.a) + distance(line.a, edge.b)
  return straight <= turned ? [line.a, line.b] : [line.b, line.a]
}

/** Moves both corners of the edge onto the suggested line. Only "Use it" calls this. */
export function putOnLine(outline: Outline, edge: Edge, line: Line): Outline {
  const [from, to] = ends(edge, line)
  return moveCorner(moveCorner(outline, edge.from, from), edge.to, to)
}

export function liesOn(edge: Edge, line: Line): boolean {
  const [from, to] = ends(edge, line)
  return distance(edge.a, from) <= SAME_PX && distance(edge.b, to) <= SAME_PX
}

export interface OpenDoubt extends Doubt {
  edge: Edge
  /** 1, 2, 3 on the photo and in the list. */
  number: number
  /** Decided, and the drawing still says the same. After "undo" it is open again. */
  settled: boolean
}

/** The doubts about edges that still exist. */
export const doubtsFor = (borders: Doubt[], edges: readonly Edge[]): OpenDoubt[] =>
  borders
    .flatMap((d) => {
      const edge = edges.find((e) => e.key === d.edge_key)
      return edge ? [{ ...d, edge }] : []
    })
    .map((d, i) => ({
      ...d,
      number: i + 1,
      settled: d.decision === 'kept' || (d.decision === 'used' && d.line !== null && liesOn(d.edge, d.line)),
    }))
