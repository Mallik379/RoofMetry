import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { getProposals } from '../api/proposals.ts'
import { useLoad } from '../api/useLoad.ts'
import { Icon } from '../components/Icon.tsx'
import { FoundInDrawing } from '../drawings/FoundInDrawing.tsx'
import type { Units } from '../units.ts'
import type { Point } from '../viewer/view.ts'
import { AboutImage } from './AboutImage.tsx'
import { useEditor, useKeys, useTool } from './context.ts'
import { readLength, writeDifference, writeLength } from './lengths.ts'
import { Handle, Label, Line, middle } from './marks.tsx'
import { newId } from './outline.ts'
import type { Outline, Reference, Result } from './types.ts'

const SHORTEST_PX = 5

function LengthForm({ name, units, first, focus, onLength, onCancel }: {
  name: string
  units: Units
  first: string
  focus?: boolean
  onLength: (m: number) => void
  onCancel?: () => void
}) {
  const id = useId()
  const [text, setText] = useState(first)
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (focus) input.current?.focus()
  }, [focus])
  useEffect(() => setText(first), [first])

  function read(event?: FormEvent) {
    event?.preventDefault()
    if (text === first && first !== '') return setError(null)
    const length = readLength(text, units)
    setError(length.ok ? null : length.message)
    if (length.ok) onLength(length.m)
  }
  return (
    <form className="field" onSubmit={read}>
      <label htmlFor={id}>{name}</label>
      <div className="with-button">
        <input
          ref={input}
          id={id}
          value={text}
          autoComplete="off"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => setText(e.target.value)}
          onBlur={() => first !== '' && read()}
          onKeyDown={(e) => e.key === 'Escape' && onCancel?.()}
        />
        {onCancel && (
          <button type="submit" className="button dark">
            Set
          </button>
        )}
      </div>
      {error && (
        <p className="field-error" id={`${id}-error`} role="alert">
          {error}
        </p>
      )}
    </form>
  )
}

function whatItMeasures(reference: Reference, result: Result | null, units: Units): string | null {
  const found = result?.scale.references.find((r) => r.id === reference.id)
  // The answer for an older length would not fit the new one.
  if (!found || Math.abs(found.given_m - reference.length_m) > 1e-9) return null
  if (found.measured_m === null || found.error_pct === null) return null
  const given = writeLength(found.given_m, units)
  const digits = units === 'ft' ? found.measured_m / 0.3048 : found.measured_m
  const measured = `${digits.toFixed(units === 'ft' ? 1 : 2)} ${units}`
  return `You entered ${given}. It measures ${measured} (${writeDifference(found.error_pct)}).`
}

const SCALE_ISSUES = [
  'one_reference', 'references_same_direction', 'references_disagree', 'coarse_image',
]

function Advice({ outline, result }: { outline: Outline; result: Result | null }) {
  const issues = result?.issues.filter((i) => SCALE_ISSUES.includes(i.code)) ?? []
  const count = outline.references.length
  return (
    <>
      {count === 1 && (
        <p className="advice">
          Now add a second length in another direction, such as front to back. If the two do not
          agree, the photo is tilted or stretched, and one length alone cannot show that.
        </p>
      )}
      {issues.filter((i) => i.code !== 'one_reference').map((i) => (
        <p key={i.code} className={`advice ${i.level}`}>
          {i.message}
        </p>
      ))}
      {count > 1 && result && issues.length === 0 && (
        <p className="advice good">The lengths agree, so the picture is not tilted or stretched.</p>
      )}
    </>
  )
}

/** Of a drawing with lines, first what was found in it. A person can always go past it. */
export function ScaleStep() {
  const { project, image, state } = useEditor()
  const { references, sections } = state.outline
  const readable = image.source_kind === 'drawing' && project.location === null
  const { data: found, error, loading, reload } = useLoad(
    useCallback(
      async (signal: AbortSignal) => (readable ? getProposals(project.id, signal) : null),
      [readable, project.id],
    ),
  )
  const [open, setOpen] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  // Whoever has begun by hand is not interrupted when the reading ends.
  const untouched = references.length === 0 && sections.length === 0 && !busy
  const isFound = found?.status === 'found'
  useEffect(() => {
    if (isFound) setOpen((now) => now ?? untouched)
  }, [isFound, untouched])
  if (isFound && (open ?? untouched)) return <FoundInDrawing found={found} onLeave={() => setOpen(false)} />
  return (
    <SetScale onBusy={setBusy}>
      {readable && loading && !found && (
        <p className="advice" role="status">
          Looking for the roof and the scale in the drawing. You can already begin yourself.
        </p>
      )}
      {readable && !loading && (error || found?.status === 'failed') && (
        <div className="advice warning stack">
          <p>{error?.message ?? found?.message}</p>
          <p>You can set the scale and draw the roof yourself.</p>
          {(error || found?.code === 'busy' || found?.code === 'too_slow') && (
            <button type="button" className="button plain" onClick={reload}>Try to read it again</button>
          )}
        </div>
      )}
      {isFound && (
        <button type="button" className="button plain" onClick={() => setOpen(true)}>
          Show what was found in the drawing
        </button>
      )}
    </SetScale>
  )
}

function SetScale({ children, onBusy }: { children: ReactNode; onBusy: (busy: boolean) => void }) {
  const { project, image, store, state, viewer, layer, goTo, setMagnify } = useEditor()
  const { outline, result } = state
  const units = project.display_units
  // The map gives the scale of an address project; lengths only check it.
  const onMap = project.location !== null
  const wanted = onMap ? 1 : 2
  const [line, setLine] = useState<{ a: Point; b: Point | null } | null>(null)
  const [adding, setAdding] = useState(outline.references.length < wanted)
  const [hover, setHover] = useState<Point | null>(null)
  const placing = adding && !line?.b
  const started = line !== null
  useEffect(() => onBusy(started), [started, onBusy])

  const inside = (p: Point): Point => ({
    x: Math.min(Math.max(p.x, 0), image.width_px),
    y: Math.min(Math.max(p.y, 0), image.height_px),
  })
  const farEnough = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y) >= SHORTEST_PX

  useTool({
    cursor: placing ? 'crosshair' : undefined,
    crosshair: placing,
    onHover: (p) => setHover(p && inside(p)),
    onClick: (at) => place(inside(at)),
  })
  function place(p: Point) {
    if (!placing) return
    if (!line) setLine({ a: p, b: null })
    else if (farEnough(line.a, p)) setLine({ a: line.a, b: p })
  }
  const cancel = () => {
    setLine(null)
    setAdding(outline.references.length < wanted)
  }
  useKeys((event) => {
    if (event.key !== 'Escape' || !line) return
    cancel()
    return true
  })

  function moveEnd(id: string, end: 'a' | 'b', to: Point) {
    const merge = `reference ${id} ${end}`
    store.change((o) => ({
      ...o,
      references: o.references.map((r) => {
        if (r.id !== id) return r
        const moved = { ...r, [end]: inside(to) }
        return farEnough(moved.a, moved.b) ? moved : r
      }),
    }), merge)
  }

  function add(length_m: number) {
    if (!line?.b) return
    const { a, b } = line
    store.change((o) => ({
      ...o,
      references: [...o.references, { id: newId('r', o.references.map((r) => r.id)), a, b, length_m }],
    }))
    setLine(null)
    setAdding(outline.references.length + 1 < wanted)
  }

  const setLength = (id: string, length_m: number) =>
    store.change((o) => ({
      ...o,
      references: o.references.map((r) => (r.id === id ? { ...r, length_m } : r)),
    }))

  const [dragged, setDragged] = useState<{ id: string; end: 'a' | 'b' } | null>(null)
  const draggedAt = dragged && outline.references.find((r) => r.id === dragged.id)?.[dragged.end]
  const magnified = draggedAt ?? (placing ? hover : null)
  useEffect(() => setMagnify(magnified), [magnified, setMagnify])
  useEffect(() => () => setMagnify(null), [setMagnify])

  const shown = line && (line.b ?? hover)
  return (
    <>
      {layer &&
        createPortal(
          <>
            {outline.references.map((r) => (
              <g key={r.id}>
                <Line viewer={viewer} a={r.a} b={r.b} />
                <Label
                  viewer={viewer}
                  at={middle(r.a, r.b)}
                  text={writeLength(r.length_m, units)}
                  className="dark"
                />
              </g>
            ))}
            {line && shown && <Line viewer={viewer} a={line.a} b={shown} className="new" />}
            {outline.references.flatMap((r, i) =>
              (['a', 'b'] as const).map((end) => (
                <Handle
                  key={r.id + end}
                  viewer={viewer}
                  at={r[end]}
                  name={`Length ${i + 1}, ${end === 'a' ? 'first' : 'second'} end`}
                  onMove={(p, _, how) => {
                    if (how === 'drag') setDragged({ id: r.id, end })
                    moveEnd(r.id, end, p)
                  }}
                  onDrop={() => {
                    store.endMerge()
                    setDragged(null)
                  }}
                  onPress={() => place(r[end])}
                />
              )),
            )}
            {line && (
              <Handle
                viewer={viewer}
                at={line.a}
                name="New length, first end"
                onMove={(p) => setLine({ ...line, a: inside(p) })}
              />
            )}
            {line?.b && (
              <Handle
                viewer={viewer}
                at={line.b}
                name="New length, second end"
                onMove={(p) => setLine({ ...line, b: inside(p) })}
              />
            )}
          </>,
          layer,
        )}
      <h2>{onMap ? 'Check the scale' : 'Set the scale'}</h2>
      <p className="soft">
        Click both ends of a line you know, then type its length.
        {onMap && ' The scale still comes from the map; you see how far your length is off.'}
      </p>
      {children}
      {outline.references.map((r, i) => (
        <div className="card" key={r.id}>
          <LengthForm
            name={`Length ${i + 1}`}
            units={units}
            first={writeLength(r.length_m, units)}
            onLength={(m) => setLength(r.id, m)}
          />
          <p className="soft">{whatItMeasures(r, result, units) ?? 'Measuring…'}</p>
          <button
            type="button"
            className="icon-button"
            aria-label={`Remove length ${i + 1}`}
            title="Remove"
            onClick={() =>
              store.change((o) => ({ ...o, references: o.references.filter((x) => x.id !== r.id) }))
            }
          >
            <Icon name="trash" />
          </button>
        </div>
      ))}
      {line?.b && (
        <div className="card">
          <LengthForm
            name="How long is this line?"
            units={units}
            first=""
            focus
            onLength={add}
            onCancel={cancel}
          />
          <p className="soft">{units === 'ft' ? 'Such as 40, 40.5 or 40\' 6"' : 'Such as 12.35'}</p>
        </div>
      )}
      {placing && (
        <p role="status">{line ? 'Now click the other end.' : 'Click the first end of a line.'}</p>
      )}
      {!adding && (
        <button type="button" className="button plain" onClick={() => setAdding(true)}>
          <Icon name="plus" />
          Add another length
        </button>
      )}
      {image.source_kind === 'photo' && !onMap && (
        <p className="advice">
          Choose a level line at roof height, such as an eave. A line on the ground gives a slightly
          wrong scale.
        </p>
      )}
      {!onMap && <Advice outline={outline} result={result} />}
      <AboutImage image={image} />
      <button type="button" className="button dark wide" onClick={() => goTo(onMap ? 'photo' : 'draw')}>
        {onMap ? 'Back to the photo' : 'Next, draw the roof'}
      </button>
    </>
  )
}
