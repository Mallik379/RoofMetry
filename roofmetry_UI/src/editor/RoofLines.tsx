/** The drawn roof over the image. */
import type { Viewer } from '../viewer/useViewer.ts'
import type { Point } from '../viewer/view.ts'
import { formatLength, type Units } from '../units.ts'
import { Label, Line, middle } from './marks.tsx'
import { contains, distance, middleOf, pointsOf, type Edge } from './outline.ts'
import { downhillOf, TYPE_NAMES } from './slopes.ts'
import type { EdgeResult, Outline, Result, Section } from './types.ts'

/** Where to draw: the viewer, or the sheet of the print view. */
export type Canvas = Pick<Viewer, 'view' | 'toScreen'>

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
  viewer: Canvas
  outline: Outline
  section: Section
  selected?: boolean
}) {
  const points = pointsOf(outline, section).map(viewer.toScreen)
  return (
    <polygon
      className={selected ? 'section selected' : 'section'}
      points={points.map((p) => `${p.x},${p.y}`).join(' ')}
    />
  )
}

export function SectionLetter({ viewer, outline, section }: {
  viewer: Canvas
  outline: Outline
  section: Section
}) {
  const p = viewer.toScreen(middleOf(pointsOf(outline, section)))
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
  viewer: Canvas
  outline: Outline
  edges: readonly Edge[]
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

/** Lines in the colour and pattern of their type, with type and length. */
export function TypedEdges({ viewer, outline, edges, result, units, chosen, short }: {
  viewer: Canvas
  outline: Outline
  edges: readonly Edge[]
  result: Result | null
  units: Units
  chosen?: string | null
  /** Only the lengths, but all of them, for the print view. */
  short?: boolean
}) {
  const all = edges.map((e) => ({ edge: e, found: resultOf(e, result) }))
  return (
    <>
      {all.map(({ edge, found }) => {
        const review = outline.edge_notes[edge.key]?.review
        const open = found?.unclear && !review
        return (
          <Line
            key={edge.key}
            viewer={viewer}
            a={edge.a}
            b={edge.b}
            className={[
              `type-${found?.type ?? 'none'}`,
              review === 'estimated' && 'estimated',
              (open || chosen === edge.key) && 'marked',
            ].filter(Boolean).join(' ')}
          />
        )
      })}
      {all.map(({ edge, found }) => {
        const text = found && edgeLabel(found, outline, units, short)
        if (!text) return null
        const room = distance(edge.a, edge.b) * viewer.view.scale
        if (!short && room < labelWidth(text) * 0.6 && chosen !== edge.key) return null
        return (
          <Label
            key={edge.key}
            viewer={viewer}
            at={middle(edge.a, edge.b)}
            text={text}
            away={labelAway(outline, edge, text)}
            className={found.unclear && !outline.edge_notes[edge.key]?.review ? 'open' : ''}
          />
        )
      })}
    </>
  )
}

function edgeLabel(found: EdgeResult, outline: Outline, units: Units, short = false): string | null {
  // Without a pitch only the flat length is known.
  const length = found.length_m ?? found.plan_length_m
  const parts = [
    !short && found.type && TYPE_NAMES[found.type],
    length !== null && formatLength(length, units),
    outline.edge_notes[found.key]?.review === 'estimated' && 'est.',
  ].filter(Boolean)
  return parts.length > 0 ? parts.join(' ') : null
}

const ARROW_PX = 58
const ARROW_ASIDE_PX = 36

/** Where the arrow of a section starts and ends, in screen pixels. */
export function arrowOf(viewer: Canvas, outline: Outline, section: Section) {
  const d = downhillOf(outline, section)
  if (!d || section.pitch12 === 0) return null
  const m = viewer.toScreen(middleOf(pointsOf(outline, section)))
  const start = { x: m.x - d.y * ARROW_ASIDE_PX - (d.x * ARROW_PX) / 2, y: m.y + d.x * ARROW_ASIDE_PX - (d.y * ARROW_PX) / 2 }
  return { start, tip: { x: start.x + d.x * ARROW_PX, y: start.y + d.y * ARROW_PX }, d }
}

/** The way water runs. */
export function Arrow({ viewer, outline, section }: {
  viewer: Canvas
  outline: Outline
  section: Section
}) {
  const arrow = arrowOf(viewer, outline, section)
  if (!arrow) return null
  const { start, d } = arrow
  return (
    <path
      className="arrow"
      transform={`translate(${start.x} ${start.y}) rotate(${(Math.atan2(d.y, d.x) * 180) / Math.PI})`}
      d={`M0 -4H${ARROW_PX - 22}V-11L${ARROW_PX} 0L${ARROW_PX - 22} 11V4H0Z`}
    />
  )
}
