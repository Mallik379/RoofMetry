/** The drawn roof over the image. */
import type { Viewer } from '../viewer/useViewer.ts'
import { toScreen, type Point } from '../viewer/view.ts'
import { formatLength, type Units } from '../units.ts'
import { Label, Line, middle } from './marks.tsx'
import { contains, distance, middleOf, pointsOf, type Edge } from './outline.ts'
import type { EdgeResult, Outline, Result, Section } from './types.ts'

/** What the server measured for an edge; null when the edge has been moved since. */
export function resultOf(edge: Edge, result: Result | null): EdgeResult | null {
  const found = result?.edges.find((e) => e.key === edge.key)
  if (!found) return null
  const same = (p: Point, q: Point) => distance(p, q) < 0.01
  const fits = (same(found.a, edge.a) && same(found.b, edge.b)) || (same(found.a, edge.b) && same(found.b, edge.a))
  return fits ? found : null
}

export const labelWidth = (text: string) => text.length * 7.7 + 20

/** Moves a label off an outer edge, away from the roof. A shared edge keeps it on the line. */
export function labelAway(outline: Outline, edge: Edge, text: string): Point {
  const section = outline.sections.find((s) => s.id === edge.sections[0])
  const length = distance(edge.a, edge.b)
  if (edge.sections.length !== 1 || !section || length === 0) return { x: 0, y: 0 }
  let n = { x: (edge.b.y - edge.a.y) / length, y: (edge.a.x - edge.b.x) / length }
  const m = middle(edge.a, edge.b)
  if (contains(pointsOf(outline, section), { x: m.x + n.x, y: m.y + n.y })) n = { x: -n.x, y: -n.y }
  const far = (Math.abs(n.x) * labelWidth(text)) / 2 + Math.abs(n.y) * 14 + 10
  return { x: n.x * far, y: n.y * far }
}

export function SectionShape({ viewer, outline, section, selected }: {
  viewer: Viewer
  outline: Outline
  section: Section
  selected?: boolean
}) {
  const points = pointsOf(outline, section).map((p) => toScreen(viewer.view, p))
  return (
    <polygon
      className={selected ? 'section selected' : 'section'}
      points={points.map((p) => `${p.x},${p.y}`).join(' ')}
    />
  )
}

export function SectionLetter({ viewer, outline, section }: {
  viewer: Viewer
  outline: Outline
  section: Section
}) {
  const p = toScreen(viewer.view, middleOf(pointsOf(outline, section)))
  return (
    <g className="letter" transform={`translate(${p.x} ${p.y})`}>
      <circle r="16" />
      <text textAnchor="middle" dominantBaseline="central">
        {section.label}
      </text>
    </g>
  )
}

/** Black lines with their flat lengths, for the step Draw. */
export function PlainEdges({ viewer, outline, edges, result, units, labels }: {
  viewer: Viewer
  outline: Outline
  edges: Edge[]
  result: Result | null
  units: Units
  labels: boolean
}) {
  return (
    <>
      {edges.map((e) => <Line key={e.key} viewer={viewer} a={e.a} b={e.b} />)}
      {labels && edges.map((e) => {
        const length = resultOf(e, result)?.plan_length_m
        if (length == null) return null
        const text = formatLength(length, units)
        if (distance(e.a, e.b) * viewer.view.scale < labelWidth(text) * 0.7) return null
        return (
          <Label key={e.key} viewer={viewer} at={middle(e.a, e.b)} text={text} away={labelAway(outline, e, text)} />
        )
      })}
    </>
  )
}
