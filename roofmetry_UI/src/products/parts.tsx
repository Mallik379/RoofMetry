/** What all product tabs share: options on the left, numbers on the right. */
import { useEffect, useId, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import type { ProductId, Products, Takeoff, TakeoffLine } from '../api/takeoffs.ts'
import { useEditor } from '../editor/context.ts'
import { WholeRoof } from '../editor/WholeRoof.tsx'
import type { Units } from '../units.ts'
import { readNumber, STATUS_WORDS, writeLine, writeNumber, type FieldUnit, type Range } from './takeoff.ts'
import { useTakeoff } from './useTakeoff.ts'

interface NumberProps {
  label: string
  value: number | null
  unit: FieldUnit
  range: Range
  /** May be left empty. */
  optional?: boolean
  hint?: string
  onChange: (value: number | null) => void
}

/** A number with its unit. What is wrong is said at once and not used. */
export function NumberField({ label, value, unit, range, optional = false, hint, onChange }: NumberProps) {
  const id = useId()
  const [text, setText] = useState(writeNumber(value, unit))
  const read = readNumber(text, unit, range, optional)
  // Follow changes from elsewhere, but leave alone what is being typed.
  useEffect(() => {
    setText((now) => {
      const typed = readNumber(now, unit, range, optional)
      const same = typed.ok && (typed.value === value ||
        (typed.value !== null && value !== null && Math.abs(typed.value - value) < 1e-6))
      return same ? now : writeNumber(value, unit)
    })
    // The limits and the unit of a field never change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value])
  return (
    <div className="field number">
      <div>
        <label htmlFor={id}>{label}</label>
        <input
          id={id}
          inputMode="decimal"
          autoComplete="off"
          value={text}
          aria-invalid={!read.ok || undefined}
          aria-describedby={`${id}-unit`}
          onChange={(e) => {
            setText(e.target.value)
            const now = readNumber(e.target.value, unit, range, optional)
            if (now.ok) onChange(now.value)
          }}
        />
        <span id={`${id}-unit`}>{unit.name}</span>
      </div>
      {hint && <p className="hint">{hint}</p>}
      {!read.ok && <p className="field-error" role="alert">{read.message}</p>}
    </div>
  )
}

function Lines({ lines, first, units }: { lines: TakeoffLine[]; first: string; units: Units }) {
  const top = lines.find((l) => l.key === first)
  const written = top && writeLine(top, units)
  const [number, ...unit] = written?.split(' ') ?? []
  return (
    <>
      {top && (
        <div role="group" aria-label={top.label}>
          <h3>{top.label}</h3>
          {written && <p className="big-area">{number} <span>{unit.join(' ')}</span></p>}
          <p className="soft"><b>{STATUS_WORDS[top.status]}.</b> {top.how}</p>
        </div>
      )}
      <table className="numbers takeoff">
        <tbody>
          {lines.filter((l) => l !== top).map((l) => (
            <tr key={l.key}>
              <th scope="row">
                {l.label}
                <small className="soft"><b>{STATUS_WORDS[l.status]}.</b> {l.how}</small>
              </th>
              <td className="strong">{writeLine(l, units) ?? '–'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

export interface Work<P extends ProductId> {
  takeoff: Takeoff<P>
  options: Products[P]['options']
  change: (options: Partial<Products[P]['options']>) => void
}

interface FrameProps<P extends ProductId> {
  product: P
  title: string
  /** What it works out, before it was asked for the first time. */
  about: string
  start: string
  /** The number that stands on top. */
  first: string
  note?: string
  children: (work: Work<P>) => ReactNode
}

export function ProductFrame<P extends ProductId>(props: FrameProps<P>) {
  const { product, title, about, start, first, note, children } = props
  const { project, state, goTo } = useEditor()
  const work = useTakeoff(project.id, product)
  const { takeoff, options } = work
  // Products belong to a confirmed roof. While the drawing differs from it, nothing can be
  // placed on it.
  const confirmed = state.status === 'confirmed' && state.save === 'saved'
  const ready = confirmed && takeoff !== null && options !== null

  return (
    <>
      {ready ? children({ takeoff, options, change: work.change }) : <WholeRoof />}
      <h2>{title}</h2>
      {!confirmed && (
        <>
          <p className="advice" role="status">
            {takeoff
              ? `The roof was changed. These numbers belong to version ${takeoff.measurement_version}. Confirm the roof, and they are worked out again with the same options.`
              : 'Confirm the roof first. Then this can be worked out.'}
          </p>
          <button type="button" className="button dark wide" onClick={() => goTo('results')}>
            Look at the results and confirm
          </button>
        </>
      )}
      {work.loading && <p role="status">Loading…</p>}
      {work.loadError && (
        <p className="advice" role="alert">
          {work.loadError}{' '}
          <button type="button" className="button plain" onClick={work.reload}>Try again</button>
        </p>
      )}
      {confirmed && !takeoff && !work.loading && !work.loadError && (
        <>
          <p>{about}</p>
          <button type="button" className="button dark wide" disabled={work.busy} onClick={work.start}>
            {work.busy ? 'Calculating…' : start}
          </button>
        </>
      )}
      {work.problem && <p className="advice blocker" role="alert">{work.problem}</p>}
      {takeoff && (
        <>
          <p className="soft" role="status">
            {work.busy ? 'Calculating…' : `From version ${takeoff.measurement_version} of the roof`}
          </p>
          {takeoff.result.issues.map((issue, i) => (
            <p key={i} className={issue.level === 'blocker' ? 'advice blocker' : issue.level === 'warning' ? 'advice yellow' : 'advice'}>
              {issue.message}
            </p>
          ))}
          <div className={work.busy || !confirmed ? 'outdated' : ''} aria-busy={work.busy}>
            <Lines lines={takeoff.result.lines} first={first} units={project.display_units} />
          </div>
          {note && <p className="advice">{note}</p>}
          {confirmed && (
            <>
              <button type="button" className="button dark wide" onClick={() => goTo('report')}>
                Go to the report
              </button>
              <p className="soft">There it can be made into a PDF of its own.</p>
            </>
          )}
        </>
      )}
    </>
  )
}

/** Puts the options into the column on the left. */
export function Options({ children }: { children: ReactNode }) {
  const { left } = useEditor()
  if (!left) return null
  return createPortal(
    <>
      <h2>Options</h2>
      {children}
    </>,
    left,
  )
}
