import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Icon } from '../components/Icon.tsx'
import { formatLength } from '../units.ts'
import { useEditor, useKeys, useTool } from './context.ts'
import { estimateOpen, findHiddenCorner, openEdges, placeHiddenCorner, WHY } from './hidden.ts'
import { Handle, Label } from './marks.tsx'
import { edgesOf, type Edge } from './outline.ts'
import { resultOf, SectionLetter, SectionShape, TypedEdges } from './RoofLines.tsx'
import { SecondLook } from './SecondLook.tsx'
import { nameOfEdge, nearestEdge, setReview } from './slopes.ts'
import type { Review } from './types.ts'
import { useCornerDrag } from './useCornerDrag.ts'

const REACH_PX = 10

const CHOICES: { review: Review; name: string; about: string }[] = [
  { review: 'confirmed', name: 'I can see it, the line is right', about: 'Counts as measured' },
  {
    review: 'estimated',
    name: 'It is hidden, this is my best estimate',
    about: 'Marked “est.” in the results',
  },
]

/** The hidden corner tool while it is in use. */
interface Finding {
  corner: string | null
  picked: string[]
}

export function CheckStep() {
  const { project, image, store, state, viewer, layer, goTo, setMagnify } = useEditor()
  const { outline, result } = state
  const units = project.display_units
  const edges = useMemo(() => edgesOf(outline), [outline])
  const open = useMemo(() => openEdges(outline, result), [outline, result])
  const [key, setKey] = useState<string | null>(open[0]?.key ?? null)
  const [finding, setFinding] = useState<Finding | null>(null)
  const corners = useCornerDrag()
  const listId = useId()
  const heading = useRef<HTMLHeadingElement>(null)

  const current = edges.find((e) => e.key === key) ?? null
  const found = current && resultOf(current, result)
  const review = current ? (outline.edge_notes[current.key]?.review ?? null) : null
  const nameOf = (e: Edge) => nameOfEdge(outline, e, resultOf(e, result)?.type ?? null)

  function look(edge: { key: string; a: Edge['a']; b: Edge['b'] } | undefined) {
    setKey(edge?.key ?? null)
    if (edge) viewer.show([edge.a, edge.b])
  }
  // The first edge that needs a decision comes into view when the step opens, and also
  // when the answer of the server arrives a moment later.
  const { show, screen } = viewer
  const ready = screen !== null
  const firstOpen = open[0]
  const [started, setStarted] = useState(false)
  useEffect(() => {
    if (started || !ready || !firstOpen) return
    setStarted(true)
    setKey(firstOpen.key)
    show([firstOpen.a, firstOpen.b])
  }, [started, ready, firstOpen, show])

  const at = open.findIndex((e) => e.key === key)
  const next = open[(at + 1) % open.length]

  function decide(value: Review) {
    if (!current) return
    store.change((o) => setReview(o, current.key, value))
    const others = open.filter((e) => e.key !== current.key)
    // Go on with the following one; stay when this was the last.
    if (at >= 0 && others.length > 0) look(others[Math.min(at, others.length - 1)])
  }

  function estimateRest() {
    store.change((o) => estimateOpen(o, result))
    setKey(null)
    heading.current?.focus() // the button is gone now
  }

  const picked = (finding?.picked ?? []).flatMap((k) => edges.find((e) => e.key === k) ?? [])
  const [first, second] = picked
  const crossing =
    finding && first && second
      ? findHiddenCorner(outline, first, second, viewer.image, finding.corner)
      : null

  useTool({
    cursor: 'default',
    crosshair: true,
    onClick: (p) => {
      const near = nearestEdge(edges, p, REACH_PX / viewer.view.scale)
      if (!near) return
      if (!finding) return setKey(near.key)
      if (finding.picked.length === 2 || finding.picked.includes(near.key)) return
      setFinding({ ...finding, picked: [...finding.picked, near.key] })
    },
  })
  useKeys((event) => {
    if (event.key !== 'Escape' || (!finding && !key)) return
    if (finding) setFinding(null)
    else setKey(null)
    return true
  })
  useEffect(() => setMagnify(corners.at), [corners.at, setMagnify])
  useEffect(() => () => setMagnify(null), [setMagnify])

  const lines = layer && createPortal(
    <>
      {outline.sections.map((s) => (
        <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} />
      ))}
      <TypedEdges viewer={viewer} outline={outline} edges={edges} result={result} units={units} chosen={key} />
      {outline.sections.map((s) => (
        <SectionLetter key={s.id} viewer={viewer} outline={outline} section={s} />
      ))}
      {picked.map((e, i) => {
        const [a, b] = [viewer.toScreen(e.a), viewer.toScreen(e.b)]
        const end = crossing?.ok ? viewer.toScreen(crossing.at) : null
        return (
          <g key={e.key} className="picked">
            <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} />
            {end && <path d={`M${a.x} ${a.y}L${end.x} ${end.y}M${b.x} ${b.y}L${end.x} ${end.y}`} />}
            <title>{i === 0 ? 'First edge' : 'Second edge'}</title>
          </g>
        )
      })}
      {corners.ids.map((id) => (
        <Handle
          key={id}
          {...corners.handle(id)}
          selected={finding?.corner === id}
          onPress={() => finding && setFinding({ ...finding, corner: finding.corner === id ? null : id })}
        />
      ))}
      {crossing?.ok && (
        <>
          <circle className="snap-ring" cx={viewer.toScreen(crossing.at).x} cy={viewer.toScreen(crossing.at).y} r="14" />
          <Label viewer={viewer} at={crossing.at} text="The corner goes here" away={{ x: 0, y: -40 }} className="dark" />
        </>
      )}
    </>,
    layer,
  )

  if (outline.sections.length === 0) {
    return (
      <>
        <h2>Check the edges</h2>
        <p>Draw the roof first. Then the app checks every edge against the photo.</p>
        <button type="button" className="button dark wide" onClick={() => goTo('draw')}>
          Draw the roof
        </button>
      </>
    )
  }

  if (finding) {
    return (
      <>
        {lines}
        <h2>Find a hidden corner</h2>
        <p className="soft">
          Pick two edges you can see, one on each side of the hidden part. The app extends them, and
          the corner goes where they meet.
        </p>
        <ul className="picks">
          {['First edge', 'Second edge'].map((word, i) => (
            <li key={word}>
              {picked[i] ? (
                <>
                  <Icon name="check" size={18} /> {nameOf(picked[i])}
                </>
              ) : (
                <span className="soft">{word}: click it on the image, or choose it below</span>
              )}
            </li>
          ))}
        </ul>
        {picked.length < 2 && (
          <div className="field">
            <label htmlFor={listId}>Edge</label>
            <select
              id={listId}
              value=""
              onChange={(e) => setFinding({ ...finding, picked: [...finding.picked, e.target.value] })}
            >
              <option value="">Choose an edge</option>
              {edges.filter((e) => !finding.picked.includes(e.key)).map((e) => (
                <option key={e.key} value={e.key}>
                  {nameOf(e)}
                </option>
              ))}
            </select>
          </div>
        )}
        <p className="soft">
          {finding.corner
            ? `Corner ${finding.corner.slice(1)} will move there.`
            : 'To move a certain corner, click that corner too.'}
        </p>
        {crossing && !crossing.ok && (
          <p className="advice warning" role="alert">
            {crossing.message}
          </p>
        )}
        {crossing?.ok && (
          <>
            <p className="advice">
              The edges at this corner will be marked as estimated, because nobody can see where they
              end.
            </p>
            <button
              type="button"
              className="button dark wide"
              onClick={() => {
                store.change((o) => placeHiddenCorner(o, crossing))
                setFinding(null)
                setKey(null)
              }}
            >
              Place the corner here
            </button>
          </>
        )}
        <div className="buttons">
          {picked.length > 0 && (
            <button type="button" className="button plain" onClick={() => setFinding({ corner: null, picked: [] })}>
              Pick other edges
            </button>
          )}
          <button type="button" className="button plain" onClick={() => setFinding(null)}>
            Cancel
          </button>
        </div>
        <p className="soft">You can still drag the corner afterwards.</p>
      </>
    )
  }

  const isPhoto = image.source_kind === 'photo'
  const count = open.length
  const estimated = Object.values(result?.totals.lengths ?? {}).reduce((sum, t) => sum + t.estimated_m, 0)
  return (
    <>
      {lines}
      <div>
        <h2 ref={heading} tabIndex={-1}>
          {count > 0
            ? `${count} ${count === 1 ? 'edge needs' : 'edges need'} a decision`
            : isPhoto ? 'No edge needs a decision' : 'Check the edges'}
        </h2>
        <p className="soft">
          {isPhoto
            ? count > 0 && `The other ${edges.length - count} edges show a clear line or are decided.`
            : 'The app does not check the lines of a drawing. You can still mark an edge as estimated.'}
        </p>
      </div>
      {isPhoto && (
        <p className="advice">
          The check can miss a border drawn along a shadow. Compare every edge with the photo.
        </p>
      )}
      <div className="field">
        <label htmlFor={listId}>Edge</label>
        <select id={listId} value={current?.key ?? ''} onChange={(e) => look(edges.find((x) => x.key === e.target.value))}>
          <option value="">Click an edge, or choose it here</option>
          {edges.map((e) => (
            <option key={e.key} value={e.key}>
              {nameOf(e)}
              {open.some((o) => o.key === e.key) ? ', needs a decision' : ''}
              {outline.edge_notes[e.key]?.review === 'estimated' ? ', estimated' : ''}
            </option>
          ))}
        </select>
      </div>
      {current && (
        <>
          <div className={found?.unclear && !review ? 'edge-card open' : 'edge-card'} role="status">
            <h3>{nameOf(current)}</h3>
            <p>{found?.unclear ? WHY[found.unclear] : isPhoto ? 'The check sees a line here.' : 'Not checked, this is a drawing.'}</p>
          </div>
          <div className="decisions" role="group" aria-label="Decision">
            {CHOICES.map((c) => (
              <button key={c.review} type="button" aria-pressed={review === c.review} onClick={() => decide(c.review)}>
                <svg width="76" height="12" className={`line line-sample type-${found?.type ?? 'none'} ${c.review}`} aria-hidden="true">
                  <line x1="2" x2="74" y1="6" y2="6" className="line-base" />
                  <line x1="4" x2="72" y1="6" y2="6" className="line-top" />
                </svg>
                <span>
                  <span className="strong">{c.name}</span>
                  <small>{c.about}</small>
                </span>
              </button>
            ))}
          </div>
          {review && (
            <button type="button" className="button plain" onClick={() => store.change((o) => setReview(o, current.key, null))}>
              Take the decision back
            </button>
          )}
          <p className="soft">Drag a corner if the line is not right yet.</p>
        </>
      )}
      {count > 0 && (at < 0 || count > 1) && (
        <div className="next-edge">
          <span className="strong">{at >= 0 ? `Edge ${at + 1} of ${count}` : ''}</span>
          <button type="button" className="button plain" onClick={() => look(next)}>
            {at >= 0 ? 'Next edge' : 'Go to the open edges'}
          </button>
        </div>
      )}
      {count > 1 && (
        <section>
          <h3>Too many to look at?</h3>
          <p>
            Look at the long edges first. The others can be marked as your best estimate in one go.
            They get “est.” in the results and the report. Undo brings them back.
          </p>
          <button type="button" className="button plain" onClick={estimateRest}>
            Mark all {count} open edges as estimated
          </button>
        </section>
      )}
      {isPhoto && <SecondLook edges={edges} nameOf={nameOf} />}
      <section>
        <h3>Need help placing a corner?</h3>
        <p>Pick two edges you can see. The corner goes where their lines would meet.</p>
        <button type="button" className="button plain" onClick={() => setFinding({ corner: null, picked: [] })}>
          <Icon name="roof" />
          Find the hidden corner
        </button>
      </section>
      {estimated > 0 && <p>Estimated so far: {formatLength(estimated, units)}</p>}
      <button type="button" className="button dark wide" onClick={() => goTo('results')}>
        Next, see the results
      </button>
    </>
  )
}
