import { useEffect, useId, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { formatArea, formatLength } from '../units.ts'
import { toImage } from '../viewer/view.ts'
import { useEditor, useKeys, useTool } from './context.ts'
import { SourceWarnings } from './FirstEstimate.tsx'
import { DATE_ISSUES } from './issues.ts'
import { Handle } from './marks.tsx'
import { edgeKey, edgesOf, middleOf, pointsOf, sectionAt } from './outline.ts'
import { Arrow, arrowOf, resultOf, SectionLetter, SectionShape, TypedEdges } from './RoofLines.tsx'
import {
  angleOf, degreesOf, downhillOf, fillPitch, hasDirection, isLowEdge, nameOfEdge, nearestEdge,
  readPitch, setDownhill, setEdgeType, setLowEdge, setPitch, sidesWithPlaces, TYPE_NAMES,
} from './slopes.ts'
import { EDGE_TYPES, type EdgeType, type Section } from './types.ts'

const REACH_PX = 10
const QUICK = Array.from({ length: 13 }, (_, i) => i)

function PitchInput({ section, source, onPitch }: {
  section: Section
  source: string | null
  onPitch: (pitch12: number | null) => void
}) {
  const id = useId()
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const { pitch12 } = section
  // Follow buttons, undo and other sections, but leave alone what is being typed.
  useEffect(() => {
    setText((now) => {
      const read = readPitch(now)
      return read.ok && read.pitch12 === pitch12 && now !== '' ? now : pitch12 === null ? '' : String(pitch12)
    })
    setError(null)
  }, [pitch12, section.id])
  return (
    <div className="field">
      <label htmlFor={id}>Pitch, rise per 12</label>
      <div className="pitch-line">
        <input
          id={id}
          inputMode="decimal"
          autoComplete="off"
          value={text}
          aria-invalid={error ? true : undefined}
          onChange={(e) => {
            setText(e.target.value)
            const read = readPitch(e.target.value)
            setError(read.ok ? null : read.message)
            if (read.ok) onPitch(read.pitch12)
          }}
        />
        <span className="soft">
          {pitch12 === null ? 'Not set yet' : `${degreesOf(pitch12).toFixed(1)} degrees`}
        </span>
      </div>
      {error && <p className="field-error" role="alert">{error}</p>}
      {source && <p className="hint">{source}</p>}
      <div className="quick" role="group" aria-label="Common pitches">
        {QUICK.map((n) => (
          <button key={n} type="button" aria-pressed={pitch12 === n} aria-label={`Pitch ${n}`} onClick={() => onPitch(n)}>
            {n}
          </button>
        ))}
      </div>
    </div>
  )
}

export function PitchStep() {
  const { project, store, state, viewer, layer, goTo } = useEditor()
  const { outline, result } = state
  const units = project.display_units
  const [sectionId, setSectionId] = useState(outline.sections[0]?.id ?? null)
  const [edgeId, setEdgeId] = useState<string | null>(null)
  const [asked, setAsked] = useState(false)
  const edges = useMemo(() => edgesOf(outline), [outline])
  const section = outline.sections.find((s) => s.id === sectionId) ?? outline.sections[0]
  const edge = edges.find((e) => e.key === edgeId)
  const ids = { side: useId(), angle: useId(), edge: useId(), type: useId() }
  const { scale } = viewer.view

  const sides = section ? sidesWithPlaces(outline, section) : []
  const low = section && sides.find((s) => isLowEdge(section, s))
  // Ask by itself for the side as soon as there is a pitch without a direction.
  const picking = asked || (section !== undefined && section.pitch12 !== null && !hasDirection(section))

  function chooseSection(id: string) {
    setSectionId(id)
    setEdgeId(null)
    setAsked(false)
  }

  useTool({
    cursor: picking ? 'crosshair' : 'default',
    crosshair: true,
    onClick: (p) => {
      if (picking && section) {
        const side = nearestEdge(sides, p, REACH_PX / scale)
        if (side) {
          store.change((o) => setLowEdge(o, section.id, side.ends))
          setAsked(false)
          return
        }
      }
      const near = nearestEdge(edges, p, REACH_PX / scale)
      if (near) return setEdgeId(near.key)
      const at = sectionAt(outline, p)
      if (at) chooseSection(at.id)
    },
  })
  useKeys((event) => {
    if (event.key !== 'Escape' || (!asked && !edgeId)) return
    setAsked(false)
    setEdgeId(null)
    return true
  })

  if (!section) {
    return (
      <>
        <h2>Set pitch and direction</h2>
        <p>Draw the roof sections first. Then each one gets its pitch here.</p>
        <button type="button" className="button dark wide" onClick={() => goTo('draw')}>
          Draw the roof
        </button>
      </>
    )
  }

  const heightsYear = (project.location?.heights?.captured_to ?? '').slice(0, 4)
  const source =
    section.pitch12 === null || !section.pitch_source
      ? null
      : section.pitch_source === 'person'
        ? 'Entered by you'
        : `From roof heights${heightsYear && `, ${heightsYear}`}`
  const areaOf = (id: string) => result?.sections.find((s) => s.id === id)?.area_m2 ?? null
  const without = outline.sections.filter((s) => s.pitch12 === null)
  const found = edge && resultOf(edge, result)
  const turned = section.downhill_deg !== null
  const arrow = turned ? arrowOf(viewer, outline, section) : null
  const lengthOf = (key: string) => {
    const e = edges.find((x) => x.key === key)
    const r = e && resultOf(e, result)
    return r?.length_m ?? r?.plan_length_m ?? null
  }

  return (
    <>
      {layer &&
        createPortal(
          <>
            {outline.sections.map((s) => (
              <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} selected={s === section} />
            ))}
            <TypedEdges viewer={viewer} outline={outline} edges={edges} result={result} units={units} chosen={edgeId} />
            {outline.sections.map((s) => (
              <g key={s.id}>
                <Arrow viewer={viewer} outline={outline} section={s} />
                <SectionLetter viewer={viewer} outline={outline} section={s} />
              </g>
            ))}
            {arrow && (
              <Handle
                viewer={viewer}
                at={toImage(viewer.view, arrow.tip)}
                name={`Turn the arrow of section ${section.label}`}
                onMove={(p) => {
                  const m = middleOf(pointsOf(outline, section))
                  store.change((o) => setDownhill(o, section.id, angleOf({ x: p.x - m.x, y: p.y - m.y })), `turn ${section.id}`)
                }}
                onDrop={() => store.endMerge()}
              />
            )}
          </>,
          layer,
        )}
      <h2>Set pitch and direction</h2>
      <p className="soft">Click a section on the image to change it.</p>
      <SourceWarnings codes={DATE_ISSUES} />
      {without.length > 0 && (
        <p className="advice">Lengths of sections without a pitch are flat lengths.</p>
      )}
      <ul className="sections">
        {outline.sections.map((s) => {
          const area = areaOf(s.id)
          return (
            <li key={s.id} className={s === section ? 'chosen' : ''}>
              <button type="button" aria-pressed={s === section} onClick={() => chooseSection(s.id)}>
                <span className="badge-letter">{s.label}</span>
                {s.pitch12 === null ? 'No pitch yet' : `${s.pitch12}/12`}
              </button>
              <span className="soft">{area === null ? 'No area yet' : formatArea(area, units)}</span>
            </li>
          )
        })}
      </ul>
      <section>
        <h3>Section {section.label}</h3>
        <PitchInput section={section} source={source} onPitch={(p) => store.change((o) => setPitch(o, section.id, p), `pitch ${section.id}`)} />
        {section.pitch12 !== null && without.length > 0 && (
          <button type="button" className="button plain" onClick={() => store.change((o) => fillPitch(o, section.pitch12!))}>
            Use this pitch for all sections without one
          </button>
        )}
        {section.pitch12 !== 0 && (
          <>
            <div className="field">
              <label htmlFor={ids.side}>Which edge does water run toward?</label>
              <select
                id={ids.side}
                value={turned ? 'turn' : low ? low.ends.join('|') : ''}
                onChange={(e) => {
                  const { value } = e.target
                  if (value === 'turn') {
                    const now = downhillOf(outline, section)
                    store.change((o) => setDownhill(o, section.id, now ? angleOf(now) : 180))
                  } else if (value) {
                    store.change((o) => setLowEdge(o, section.id, value.split('|') as [string, string]))
                  }
                  setAsked(false)
                }}
              >
                {!turned && !low && <option value="">Choose a side</option>}
                {sides.map((s, i) => {
                  const length = lengthOf(edgeKey(...s.ends))
                  return (
                    <option key={i} value={s.ends.join('|')}>
                      The {s.place} side{length !== null && `, ${formatLength(length, units)}`}
                    </option>
                  )
                })}
                <option value="turn">None of them, turn the arrow</option>
              </select>
            </div>
            {picking ? (
              <p role="status">Click that side of section {section.label} on the image.</p>
            ) : (
              <button type="button" className="button plain" onClick={() => setAsked(true)}>
                Click the side on the image
              </button>
            )}
            {turned && (
              <div className="field">
                <label htmlFor={ids.angle}>Direction of the arrow in degrees</label>
                <input
                  id={ids.angle}
                  type="number"
                  min={0}
                  max={359}
                  value={section.downhill_deg!}
                  onChange={(e) => {
                    const deg = e.target.valueAsNumber
                    if (Number.isFinite(deg)) store.change((o) => setDownhill(o, section.id, deg), `turn ${section.id}`)
                  }}
                />
                <p className="hint">0 is up on the image, 90 is right. You can also drag its tip.</p>
              </div>
            )}
          </>
        )}
      </section>
      <section>
        <h3>Type of an edge</h3>
        <div className="field">
          <label htmlFor={ids.edge}>Edge</label>
          <select id={ids.edge} value={edge?.key ?? ''} onChange={(e) => setEdgeId(e.target.value || null)}>
            <option value="">Click an edge, or choose it here</option>
            {edges.map((e) => (
              <option key={e.key} value={e.key}>
                {nameOfEdge(outline, e, resultOf(e, result)?.type ?? null)}
              </option>
            ))}
          </select>
        </div>
        {edge && (
          <div className="field">
            <label htmlFor={ids.type}>Type</label>
            <select
              id={ids.type}
              value={outline.edge_notes[edge.key]?.type ?? ''}
              onChange={(e) =>
                store.change((o) => setEdgeType(o, edge.key, (e.target.value || null) as EdgeType | null))
              }
            >
              <option value="">
                {found?.suggested_type ? `${TYPE_NAMES[found.suggested_type]} (suggested)` : 'Suggested once the pitch is set'}
              </option>
              {EDGE_TYPES.map((t) => (
                <option key={t} value={t}>
                  {TYPE_NAMES[t]}
                </option>
              ))}
            </select>
          </div>
        )}
      </section>
      <button type="button" className="button dark wide" onClick={() => goTo('check')}>
        Next, check the edges
      </button>
    </>
  )
}
