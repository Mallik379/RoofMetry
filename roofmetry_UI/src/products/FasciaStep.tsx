import { useMemo } from 'react'
import { createPortal } from 'react-dom'
import { useEditor, useTool } from '../editor/context.ts'
import { Label, Line, middle } from '../editor/marks.tsx'
import { distance, edgesOf } from '../editor/outline.ts'
import { labelAway, labelWidth, SectionShape } from '../editor/RoofLines.tsx'
import { formatLength } from '../units.ts'
import { NumberField, Options, ProductFrame, type Work } from './parts.tsx'
import { LONG, PERCENT, SHORT } from './takeoff.ts'

export const FasciaStep = () => (
  <ProductFrame
    product="fascia"
    title="Fascia and soffit"
    about="The app adds up the level borders and the rakes, and counts the boards."
    start="Work out the fascia"
    first="length"
    note="These are edges where fascia fits. Whether a board is there today cannot be seen from above."
  >
    {(work) => <Fascia {...work} />}
  </ProductFrame>
)

const OVERHANG = { min: 0, max: 3 }

function Fascia({ takeoff, options, change }: Work<'fascia'>) {
  const { project, state, viewer, layer } = useEditor()
  const { outline } = state
  const units = project.display_units
  const edges = useMemo(() => new Map(edgesOf(outline).map((e) => [e.key, e])), [outline])
  const boards = (takeoff.result.drawing.edges ?? []).map((e) => ({
    ...e, a: { x: e.a[0], y: e.a[1] }, b: { x: e.b[0], y: e.b[1] },
  }))
  useTool({ cursor: 'default' })
  return (
    <>
      {layer && createPortal(
        <>
          {outline.sections.map((s) => <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} />)}
          {[...edges.values()].map((e) => <Line key={e.key} viewer={viewer} a={e.a} b={e.b} className="thin" />)}
          {boards.map((e) => (
            <Line key={e.key} viewer={viewer} a={e.a} b={e.b} className={`product type-${e.kind === 'rake' ? 'rake' : 'eave'}`} />
          ))}
          {boards.map((e) => {
            const edge = edges.get(e.key)
            const text = e.length_m === null ? '' : formatLength(e.length_m, units)
            if (!edge || !text || distance(e.a, e.b) * viewer.view.scale < labelWidth(text) * 0.6) return null
            return <Label key={e.key} viewer={viewer} at={middle(e.a, e.b)} text={text} away={labelAway(outline, edge, text)} />
          })}
        </>,
        layer,
      )}
      <Options>
        <NumberField
          label="Board length" value={options.board_length_m} unit={LONG[units]} range={{ min: 0.5, max: 12 }}
          onChange={(v) => change({ board_length_m: v! })}
        />
        <NumberField
          label="Waste" value={options.waste_pct} unit={PERCENT} range={{ min: 0, max: 100 }}
          onChange={(v) => change({ waste_pct: v! })}
        />
        <NumberField
          label="Board height" value={options.board_height_m} unit={SHORT[units]} range={{ min: 0, max: 1, above: true }}
          optional onChange={(v) => change({ board_height_m: v })}
        />
        <NumberField
          label="Overhang at eaves" value={options.overhang_eave_m} unit={SHORT[units]} range={OVERHANG}
          optional onChange={(v) => change({ overhang_eave_m: v })}
        />
        <NumberField
          label="Overhang at rakes" value={options.overhang_rake_m} unit={SHORT[units]} range={OVERHANG}
          optional onChange={(v) => change({ overhang_rake_m: v })}
        />
        <p className="soft">
          Leave a field empty if you do not know it. The value then shows as not available, never as zero.
        </p>
        <ul className="legend">
          <li><i className="gutter" /> Level fascia</li>
          <li><i className="rake" /> Rake fascia</li>
        </ul>
      </Options>
    </>
  )
}
