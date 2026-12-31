import { useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import type { CommercialOptions, Level, Parapet, RoofObject, TakeoffLine } from '../api/takeoffs.ts'
import { Icon, type IconName } from '../components/Icon.tsx'
import { useEditor, useKeys, useTool } from '../editor/context.ts'
import { Handle, Label, Line } from '../editor/marks.tsx'
import { contains, distance, edgesOf, middleOf, pointsOf, signedArea } from '../editor/outline.ts'
import { nameOfEdge, nearestEdge } from '../editor/slopes.ts'
import { formatDistance, formatLength, M_PER_FT } from '../units.ts'
import type { Point } from '../viewer/view.ts'
import { NumberField, Options, ProductFrame, type Work } from './parts.tsx'
import { LONG, PERCENT, setLevelHeight, shadesOf, SHORT } from './takeoff.ts'

const REACH_PX = 12
const ARROW_PX = 46
const PARAPET = { min: 0, max: 5, above: true }

type Mode = 'select' | 'parapet' | 'object' | 'drain'
type Chosen = { kind: 'parapet'; edge: string } | { kind: 'object' | 'drain'; at: number }

const MODES: { id: Mode; icon: IconName; name: string; help: string }[] = [
  { id: 'select', icon: 'select', name: 'Select', help: 'Click a parapet, an object or a drain to change or remove it.' },
  { id: 'parapet', icon: 'roof', name: 'Parapet', help: 'Click the outer borders that have a parapet.' },
  { id: 'object', icon: 'section', name: 'Object', help: 'Click the corners of the object. Click the first corner again to finish.' },
  { id: 'drain', icon: 'plus', name: 'Drain', help: 'Click where each drain is. Drag a drain to move it.' },
]

export const CommercialStep = () => (
  <ProductFrame
    product="commercial"
    title="Commercial roof"
    about="The app works out levels, low-slope areas, parapets, rooftop objects and the membrane."
    start="Work out the commercial roof"
    first="field"
  >
    {(work) => <Commercial {...work} />}
  </ProductFrame>
)

const at = ([x, y]: [number, number]): Point => ({ x, y })

function Commercial({ takeoff, options, change }: Work<'commercial'>) {
  const { project, state, viewer, layer } = useEditor()
  const { outline, result } = state
  const units = project.display_units
  const [mode, setMode] = useState<Mode>('select')
  const [chosen, setChosen] = useState<Chosen | null>(null)
  const [drawn, setDrawn] = useState<Point[]>([])
  const [high, setHigh] = useState(units === 'ft' ? 3 * M_PER_FT : 1)
  const { drawing, lines } = takeoff.result
  const edges = useMemo(() => edgesOf(outline), [outline])
  const outer = useMemo(() => edges.filter((e) => e.sections.length === 1), [edges])
  const { levels = [], falls = [] } = drawing
  const shades = shadesOf(levels)
  const parapets = (options.parapets ?? drawing.parapets ?? []).filter((p) => outer.some((e) => e.key === p.edge))
  const objects: RoofObject[] = (options.objects ?? drawing.objects ?? [])
    .map(({ points, height_m, label }) => ({ points, height_m, label }))
  const { drains } = options
  const reach = REACH_PX / viewer.view.scale

  const setParapets = (list: Parapet[] | null) => change({ parapets: list })
  const setObjects = (list: RoofObject[] | null) => change({ objects: list })
  const nameOf = (key: string) => {
    const edge = outer.find((e) => e.key === key)!
    return nameOfEdge(outline, edge, result?.edges.find((e) => e.key === key)?.type ?? null)
  }

  function choose(next: Mode) {
    setMode(next)
    setChosen(null)
    setDrawn([])
  }
  function finish() {
    if (drawn.length < 3) return
    setObjects([...objects, { points: drawn.map((p): [number, number] => [p.x, p.y]), height_m: null, label: '' }])
    setDrawn([])
  }
  function remove() {
    if (!chosen) return
    if (chosen.kind === 'parapet') setParapets(parapets.filter((p) => p.edge !== chosen.edge))
    else if (chosen.kind === 'object') setObjects(objects.filter((_, i) => i !== chosen.at))
    else change({ drains: drains.filter((_, i) => i !== chosen.at) })
    setChosen(null)
  }

  useTool({
    cursor: mode === 'select' ? 'default' : 'crosshair',
    crosshair: true,
    onClick: (p) => {
      if (mode === 'object') {
        if (drawn.length >= 3 && distance(p, drawn[0]!) <= reach) return finish()
        // The second click of a double click is not another corner.
        if (drawn.length > 0 && distance(p, drawn.at(-1)!) < reach / 4) return
        return setDrawn([...drawn, p])
      }
      if (mode === 'drain') return change({ drains: [...drains, p] })
      if (mode === 'parapet') {
        const edge = nearestEdge(outer, p, reach)
        if (!edge) return
        const others = parapets.filter((x) => x.edge !== edge.key)
        return setParapets(others.length < parapets.length ? others : [...parapets, { edge: edge.key, height_m: high }])
      }
      const object = objects.findIndex((o) => contains(o.points.map(at), p))
      if (object >= 0) return setChosen({ kind: 'object', at: object })
      const wall = nearestEdge(outer.filter((e) => parapets.some((x) => x.edge === e.key)), p, reach)
      setChosen(wall && { kind: 'parapet', edge: wall.key })
    },
  })
  useKeys((event) => {
    const { key } = event
    if (key === 'Enter' && drawn.length >= 3) finish()
    else if (key === 'Backspace' && drawn.length > 0) setDrawn(drawn.slice(0, -1))
    else if (key === 'Escape' && drawn.length > 0) setDrawn([])
    else if (key === 'Escape' && (chosen || mode !== 'select')) choose('select')
    else if ((key === 'Delete' || key === 'Backspace') && chosen) remove()
    else return
    return true
  })

  const wall = chosen?.kind === 'parapet' ? parapets.find((p) => p.edge === chosen.edge) : undefined
  const line = (key: string) => lines.find((l) => l.key === key)
  return (
    <>
      {layer && createPortal(
        <>
          {levels.flatMap((level) => level.sections.map((id) => {
            const section = outline.sections.find((s) => s.id === id)
            return section && (
              <polygon
                key={id}
                className={`level shade-${shades.get(level.id)}`}
                points={pointsOf(outline, section).map(viewer.toScreen).map((p) => `${p.x},${p.y}`).join(' ')}
              />
            )
          }))}
          {edges.map((e) => <Line key={e.key} viewer={viewer} a={e.a} b={e.b} className="thin" />)}
          {falls.map((f) => {
            const p = viewer.toScreen(f)
            const little = f.little_fall ? 'fall little' : 'fall'
            return f.bearing_deg === null ? (
              <circle key={f.section} className={little} cx={p.x} cy={p.y} r="6" />
            ) : (
              <path
                key={f.section}
                className={little}
                transform={`translate(${p.x} ${p.y}) rotate(${f.bearing_deg - 90})`}
                d={`M${-ARROW_PX / 2} -2H${ARROW_PX / 2 - 14}V-8L${ARROW_PX / 2} 0L${ARROW_PX / 2 - 14} 8V2H${-ARROW_PX / 2}Z`}
              />
            )
          })}
          {objects.map((o, i) => (
            <polygon
              key={i}
              className={chosen?.kind === 'object' && chosen.at === i ? 'rooftop chosen' : 'rooftop'}
              points={o.points.map(at).map(viewer.toScreen).map((p) => `${p.x},${p.y}`).join(' ')}
            />
          ))}
          {parapets.map((p) => {
            const edge = outer.find((e) => e.key === p.edge)!
            return (
              <Line
                key={p.edge} viewer={viewer} a={edge.a} b={edge.b}
                className={wall === p ? 'parapet marked' : 'parapet'}
              />
            )
          })}
          {drawn.length > 0 && (
            <g className="rooftop-new">
              <polyline points={drawn.map(viewer.toScreen).map((p) => `${p.x},${p.y}`).join(' ')} />
              {drawn.map(viewer.toScreen).map((p, i) => <circle key={i} cx={p.x} cy={p.y} r={i === 0 ? 8 : 5} />)}
            </g>
          )}
          {levels.map((level) => (
            <Label
              key={level.id} viewer={viewer} at={middleOfLevel(level)} className="dark" away={{ x: 0, y: -34 }}
              text={`Level ${level.id}${level.height_m === null ? '' : `, ${formatDistance(level.height_m, units)} high`}`}
            />
          ))}
          {drains.map((d, i) => (
            <Handle
              key={i} viewer={viewer} kind="drain" at={d} name={`Drain ${i + 1}`}
              selected={chosen?.kind === 'drain' && chosen.at === i}
              onSelect={() => setChosen({ kind: 'drain', at: i })}
              onMove={(p) => change({ drains: drains.map((x, k) => (k === i ? p : x)) })}
            />
          ))}
        </>,
        layer,
      )}
      <Options>
        <div className="modes" role="group" aria-label="What a click on the picture does">
          {MODES.map((m) => (
            <button key={m.id} type="button" className="button plain" aria-pressed={mode === m.id} onClick={() => choose(m.id)}>
              <Icon name={m.icon} /> {m.name}
            </button>
          ))}
        </div>
        <p className="soft" role="status">{MODES.find((m) => m.id === mode)!.help}</p>
        {drawn.length > 0 && (
          <div className="buttons">
            <button type="button" className="button dark" disabled={drawn.length < 3} onClick={finish}>Finish the object</button>
            <button type="button" className="button plain" onClick={() => setDrawn([])}>Cancel</button>
          </div>
        )}
        {wall && (
          <section>
            <h3>{nameOf(wall.edge)}</h3>
            <NumberField
              key={wall.edge} label="Height of this parapet" value={wall.height_m} unit={LONG[units]} range={PARAPET}
              onChange={(v) => setParapets(parapets.map((p) => (p === wall ? { ...p, height_m: v! } : p)))}
            />
          </section>
        )}
        {chosen && (
          <button type="button" className="button plain wide" onClick={remove}>
            <Icon name="trash" />
            {chosen.kind === 'parapet' ? 'Remove this parapet' : `Remove ${chosen.kind} ${chosen.at + 1}`}
          </button>
        )}
        <Marked
          title="Parapets" line={line('parapet_length')} list={options.parapets} count={parapets.length}
          onSet={(yes) => setParapets(yes === null ? null : yes ? parapets : [])}
        >
          {parapets.length > 0 && (
            <ul className="marked">
              {parapets.map((p) => (
                <li key={p.edge}>
                  <button
                    type="button" className="link" aria-pressed={wall === p}
                    onClick={() => {
                      choose('select')
                      setChosen({ kind: 'parapet', edge: p.edge })
                    }}
                  >
                    {nameOf(p.edge)}
                  </button>
                  <span>{formatLength(p.height_m, units)} high</span>
                </li>
              ))}
            </ul>
          )}
          <NumberField
            label="Height of new ones" value={high} unit={LONG[units]} range={PARAPET} onChange={(v) => setHigh(v!)}
          />
          {parapets.length < outer.length && (
            <button
              type="button" className="button plain wide"
              onClick={() => setParapets(outer.map((e) =>
                parapets.find((p) => p.edge === e.key) ?? { edge: e.key, height_m: high }))}
            >
              Put one on every outer border
            </button>
          )}
        </Marked>
        <Marked
          title="Rooftop objects" line={line('objects')} list={options.objects} count={objects.length}
          onSet={(yes) => {
            setObjects(yes === null ? null : yes ? objects : [])
            setChosen(null)
          }}
        >
          {objects.length > 0 && (
            <ul className="marked">
              {objects.map((o, i) => (
                <li key={i}>
                  <button
                    type="button" className="link"
                    onClick={() => {
                      choose('select')
                      setChosen({ kind: 'object', at: i })
                    }}
                  >
                    {o.label || `Object ${i + 1}`}
                  </button>
                  {o.height_m !== null && <span>{formatLength(o.height_m, units)} high</span>}
                </li>
              ))}
            </ul>
          )}
        </Marked>
        <section>
          <h3>Drains</h3>
          <p className="soft">
            {drains.length > 0 ? `${drains.length} placed by you.` : 'No free source shows drains. Place them on the picture.'}
          </p>
        </section>
        <section>
          <h3>Heights and material</h3>
          {levels.map((level) => (
            <NumberField
              key={level.id} label={`Height of level ${level.id}`} unit={LONG[units]} range={{ min: 0, max: 500, above: true }}
              optional value={typedHeight(options, level)}
              hint={level.height_from === 'heights' ? `${formatLength(level.height_m!, units)} from the roof heights.` : undefined}
              onChange={(v) => change({ level_heights: setLevelHeight(options.level_heights, level, v) })}
            />
          ))}
          <NumberField
            label="Height of curbs" value={options.curb_height_m} unit={SHORT[units]} range={{ min: 0, max: 2 }}
            onChange={(v) => change({ curb_height_m: v! })}
          />
          <NumberField
            label="Waste" value={options.waste_pct} unit={PERCENT} range={{ min: 0, max: 100 }}
            onChange={(v) => change({ waste_pct: v! })}
          />
        </section>
        <ul className="legend">
          <li><i className="parapet" /> Parapet</li>
          <li><i className="rooftop" /> Object</li>
          <li><i className="fall" /> Water runs this way</li>
          <li><i className="fall little" /> Falls less than 1/4 inch per foot</li>
          <li><i className="drain" /> Drain</li>
        </ul>
      </Options>
    </>
  )

  /** In the largest section of the level, where the sign has the most room. */
  function middleOfLevel(level: Level): Point {
    const shapes = level.sections.flatMap((id) => {
      const section = outline.sections.find((s) => s.id === id)
      return section ? [pointsOf(outline, section)] : []
    })
    const size = (points: Point[]) => Math.abs(signedArea(points))
    const largest = shapes.reduce<Point[]>((a, b) => (a.length === 0 || size(b) > size(a) ? b : a), [])
    return largest.length > 0 ? middleOf(largest) : { x: 0, y: 0 }
  }
}

const typedHeight = (options: CommercialOptions, level: Level) =>
  options.level_heights.find((h) => level.sections.includes(h.section))?.height_m ?? null

/** Parapets or objects: what the app proposes, or what a person decided. */
function Marked({ title, line, list, count, onSet, children }: {
  title: string
  line: TakeoffLine | undefined
  list: unknown[] | null
  count: number
  /** true keeps those there are, false says there are none, null starts again. */
  onSet: (yes: boolean | null) => void
  children?: React.ReactNode
}) {
  const what = title.toLowerCase()
  const proposed = list === null && line?.status === 'proposed'
  return (
    <section aria-label={title}>
      <h3>{title}</h3>
      <p className="soft">
        {list !== null
          ? count > 0 ? `${count} confirmed by you.` : 'You said that there are none.'
          : proposed
            ? count > 0 ? `The app proposes ${count} from the roof heights.` : 'The app found none in the roof heights.'
            : 'Not marked yet.'}
      </p>
      {children}
      <div className="buttons">
        {proposed && count > 0 && (
          <button type="button" className="button dark" onClick={() => onSet(true)}>
            Confirm {count}<span className="hidden"> {what}</span>
          </button>
        )}
        {(list === null || count > 0) && (
          <button type="button" className="button plain" onClick={() => onSet(false)}>
            {count > 0 ? 'Remove all' : 'There are none'}<span className="hidden"> {what}</span>
          </button>
        )}
        {list !== null && (
          <button type="button" className="button plain" onClick={() => onSet(null)}>
            Start again<span className="hidden"> with {what}</span>
          </button>
        )}
      </div>
    </section>
  )
}
