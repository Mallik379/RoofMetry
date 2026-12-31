import { useId, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import type { Downspout, GutterOptions } from '../api/takeoffs.ts'
import { Icon } from '../components/Icon.tsx'
import { useEditor, useKeys, useTool } from '../editor/context.ts'
import { Handle, Label, Line, middle } from '../editor/marks.tsx'
import { distance, edgesOf } from '../editor/outline.ts'
import { labelAway, SectionShape } from '../editor/RoofLines.tsx'
import { formatLength } from '../units.ts'
import { NumberField, Options, ProductFrame, type Work } from './parts.tsx'
import { APART, eavesOf, hangOn, placeOfSpout, RAIN, turnsOf } from './takeoff.ts'

const REACH_PX = 24

export const GuttersStep = () => (
  <ProductFrame
    product="gutter"
    title="Gutters"
    about="The app joins the eaves into runs, counts corners and end caps, and proposes downspouts."
    start="Work out the gutters"
    first="length"
  >
    {(work) => <Gutters {...work} />}
  </ProductFrame>
)

function Gutters({ takeoff, options, change }: Work<'gutter'>) {
  const { project, state, viewer, layer } = useEditor()
  const { outline } = state
  const units = project.display_units
  const sizeId = useId()
  const [adding, setAdding] = useState(false)
  const [chosen, setChosen] = useState<number | null>(null)
  const { drawing } = takeoff.result
  const runs = drawing.runs ?? []
  const eaves = eavesOf(outline, runs.flatMap((r) => r.edges))
  const edges = useMemo(() => new Map(edgesOf(outline).map((e) => [e.key, e])), [outline])
  const spouts: Downspout[] = (options.downspouts ?? drawing.downspouts ?? [])
    .filter((d) => eaves.some((e) => e.key === d.edge))
    .map(({ edge, t }) => ({ edge, t }))
  const place = (downspouts: Downspout[] | null) => change({ downspouts })

  useTool({
    cursor: adding ? 'crosshair' : 'default',
    crosshair: adding,
    onClick: (p) => {
      if (!adding) return setChosen(null)
      const near = hangOn(eaves, p)
      if (!near || near.distance > REACH_PX / viewer.view.scale) return
      place([...spouts, { edge: near.edge, t: near.t }])
      setChosen(spouts.length)
      setAdding(false)
    },
  })
  const remove = () => {
    place(spouts.filter((_, i) => i !== chosen))
    setChosen(null)
  }
  useKeys((event) => {
    if (event.key === 'Escape' && (adding || chosen !== null)) {
      setAdding(false)
      setChosen(null)
      return true
    }
    if ((event.key === 'Delete' || event.key === 'Backspace') && chosen !== null) {
      remove()
      return true
    }
  })

  return (
    <>
      {layer && createPortal(
        <>
          {outline.sections.map((s) => <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} />)}
          {[...edges.values()].map((e) => <Line key={e.key} viewer={viewer} a={e.a} b={e.b} className="thin" />)}
          {eaves.map((e) => <Line key={e.key} viewer={viewer} a={e.a} b={e.b} className="type-eave product" />)}
          {runs.flatMap((r) => turnsOf(r.points, r.closed).map((p, i) => {
            const at = viewer.toScreen(p)
            return <circle key={`${r.id} ${i}`} className="turn" cx={at.x} cy={at.y} r="8" />
          }))}
          {runs.map((r) => {
            const long = eavesOf(outline, r.edges)
              .reduce<(typeof eaves)[number] | null>((a, b) => (!a || distance(b.a, b.b) > distance(a.a, a.b) ? b : a), null)
            const edge = long && edges.get(long.key)
            if (!edge) return null
            const text = `Run ${r.id}, ${formatLength(r.length_m, units)}`
            return <Label key={r.id} viewer={viewer} at={middle(edge.a, edge.b)} text={text} away={labelAway(outline, edge, text)} />
          })}
          {spouts.map((d, i) => (
            <Handle
              key={i}
              viewer={viewer}
              kind="spout"
              at={placeOfSpout(eaves, d)!}
              name={`Downspout ${i + 1}`}
              selected={chosen === i}
              onSelect={() => setChosen(i)}
              onMove={(p) => {
                const near = hangOn(eaves, p)
                setChosen(i)
                if (near) place(spouts.map((x, k) => (k === i ? { edge: near.edge, t: near.t } : x)))
              }}
            />
          ))}
        </>,
        layer,
      )}
      <Options>
        <NumberField
          label="Downspout every" value={options.ft_per_downspout} unit={APART[units]} range={{ min: 10, max: 80 }}
          onChange={(v) => change({ ft_per_downspout: v! })}
        />
        <NumberField
          label="Heaviest rain" value={options.rainfall_in_per_hr} unit={RAIN[units]} range={{ min: 0, max: 30, above: true }}
          optional hint="Leave it empty to go by the distance only."
          onChange={(v) => change({ rainfall_in_per_hr: v })}
        />
        <div className="field">
          <label htmlFor={sizeId}>Downspout size</label>
          <select
            id={sizeId}
            value={options.downspout}
            onChange={(e) => change({ downspout: e.target.value as GutterOptions['downspout'] })}
          >
            <option value="2x3">2 × 3 in</option>
            <option value="3x4">3 × 4 in</option>
          </select>
        </div>
        <button type="button" className="button plain wide" aria-pressed={adding} onClick={() => setAdding(!adding)}>
          <Icon name="plus" /> Add a downspout
        </button>
        {adding && <p role="status">Click a gutter on the picture. Escape stops.</p>}
        {chosen !== null && spouts[chosen] && (
          <button type="button" className="button plain wide" onClick={remove}>
            <Icon name="trash" /> Remove downspout {chosen + 1}
          </button>
        )}
        {options.downspouts !== null && (
          <button
            type="button"
            className="button plain wide"
            onClick={() => {
              place(null)
              setChosen(null)
            }}
          >
            Use the app’s proposal
          </button>
        )}
        <ul className="legend">
          <li><i className="gutter" /> Gutter</li>
          <li><i className="spout" /> Downspout, drag to move</li>
          <li><i className="turn" /> Corner</li>
        </ul>
      </Options>
    </>
  )
}
