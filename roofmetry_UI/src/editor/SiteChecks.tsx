/** Numbers a person measured on site, beside those of the drawing. */
import { useCallback, useId, useMemo, useState, type FormEvent } from 'react'
import { addCheck, listChecks, type Check } from '../api/checks.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { useEditor } from './context.ts'
import {
  checkable, kindOf, readValue, UNITS_OF, usualUnit, writeDifferenceOf, writeGap, writeValue,
  type Checkable,
} from './checkable.ts'

interface Props {
  /** The roof as it is now is confirmed: values belong to a confirmed roof. */
  confirmed: boolean
  /** The number to enter now, or null when nothing is being entered. */
  adding: string | null
  onAdd: (key: string | null) => void
  /** Makes a border stand out on the photo. */
  onLook: (edge: string) => void
}

export function SiteChecks({ confirmed, adding, onAdd, onLook }: Props) {
  const { project, state, store, viewer, goTo } = useEditor()
  const { outline, result } = state
  const units = project.display_units
  const list = useLoad(useCallback((s: AbortSignal) => listChecks(project.id, s), [project.id]))
  const numbers = useMemo(() => (result ? checkable(outline, result) : []), [outline, result])
  const checks = list.data ?? []
  // The server decides what is too far apart; it asks again after every change of the drawing.
  const apart = (result?.issues ?? []).flatMap((issue) => {
    if (issue.code !== 'site_check_differs' || !issue.edge_key) return []
    const number = numbers.find((n) => n.key === `edge:${issue.edge_key}`)
    const check = checks.find((c) => c.key === number?.key)
    return number?.value && check ? [{ edge: issue.edge_key, name: number.name, gap: check.value - number.value }] : []
  })

  function show(edge: string) {
    onLook(edge)
    viewer.show(edge.split('|').flatMap((id) => outline.corners[id] ?? []))
  }

  return (
    <section aria-label="Checked on site">
      <h3>Checked on site</h3>
      {checks.length > 0 && (
        <table className="numbers checks">
          <thead>
            <tr>
              <th scope="col">Number</th>
              <th scope="col">Drawing</th>
              <th scope="col">On site</th>
              <th scope="col">Difference</th>
            </tr>
          </thead>
          <tbody>
            {checks.map((c) =>
              row(c, numbers.find((n) => n.key === c.key)),
            )}
          </tbody>
        </table>
      )}
      {apart.map(({ edge, name, gap }) => (
        <div key={edge} className="advice yellow" role="status">
          <p>
            <strong>
              Your site value is {writeGap(gap, units)} {gap > 0 ? 'longer' : 'shorter'}.
            </strong>{' '}
            Correct this border? {name}
          </p>
          <div className="buttons">
            <button type="button" className="button dark" onClick={() => show(edge)}>
              Show this border
            </button>
            <button type="button" className="link" onClick={() => goTo('draw')}>
              Go to Draw
            </button>
          </div>
        </div>
      ))}
      {checks.length === 0 && !list.error && (
        <p className="soft">Did you measure something on site? The report shows both numbers.</p>
      )}
      {list.error && (
        <p className="advice" role="alert">
          The values from the site could not be loaded.{' '}
          <button type="button" className="button plain" onClick={list.reload}>
            Try again
          </button>
        </p>
      )}
      {confirmed ? (
        <button type="button" className="button plain wide" onClick={() => onAdd('')}>
          Add a value from the site
        </button>
      ) : (
        <p className="soft">You can add values once the roof is confirmed.</p>
      )}
      {adding !== null && confirmed && (
        <AddDialog
          numbers={numbers}
          first={adding}
          onClose={() => onAdd(null)}
          onSaved={(answer) => {
            store.showResult(answer)
            list.reload()
            onAdd(null)
          }}
        />
      )}
    </section>
  )

  function row(check: Check, number: Checkable | undefined) {
    const kind = kindOf(check)
    const drawn = number?.value ?? null
    const write = (value: number) => (kind ? writeValue(value, kind, units) : String(value))
    const wrong = apart.some((a) => `edge:${a.edge}` === check.key)
    return (
      <tr key={check.key}>
        <th scope="row">
          {number?.name ?? check.label ?? 'A border that is no longer in the drawing'}
          <small className="soft">{check.note}</small>
        </th>
        <td>{drawn === null ? '–' : write(drawn)}</td>
        <td className="strong">{write(check.value)}</td>
        <td>
          {kind && drawn !== null && (
            <span className={wrong ? 'badge yellow' : 'badge'}>
              {writeDifferenceOf(check.value, drawn, kind, units)}
            </span>
          )}
        </td>
      </tr>
    )
  }
}

interface AddProps {
  numbers: Checkable[]
  /** Its key, or '' to let the person choose. */
  first: string
  onClose: () => void
  onSaved: (result: Awaited<ReturnType<typeof addCheck>>['result']) => void
}

function AddDialog({ numbers, first, onClose, onSaved }: AddProps) {
  const { project } = useEditor()
  const units = project.display_units
  const id = useId()
  const [key, setKey] = useState(first)
  const [unit, setUnit] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [note, setNote] = useState('')
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const chosen = numbers.find((n) => n.key === key)
  const kind = chosen?.kind ?? 'length'
  const usual = usualUnit(kind, units)
  const inUnit = UNITS_OF[kind].some((u) => u.value === unit) ? unit! : usual
  const read = readValue(text, kind, inUnit)
  const shortNote = note.trim().length < 5

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setChecked(true)
    setProblem(null)
    if (!chosen || !read.ok || shortNote) return
    setBusy(true)
    try {
      const { result } = await addCheck(project.id, {
        key, value: read.value, unit: read.unit, note: note.trim(),
      })
      onSaved(result)
    } catch (error) {
      setProblem(asApiError(error).message)
      setBusy(false)
    }
  }

  return (
    <Dialog title="Add a value from the site" onCancel={onClose}>
      <form className="form" noValidate onSubmit={(event) => void submit(event)}>
        <div className="field">
          <label htmlFor={`${id}-key`}>What did you measure?</label>
          <select
            id={`${id}-key`}
            value={key}
            data-first-focus={first === '' || undefined}
            onChange={(e) => setKey(e.target.value)}
          >
            <option value="">Choose…</option>
            {['Totals', 'Borders', 'Sections'].map((group) => (
              <optgroup key={group} label={group}>
                {numbers.filter((n) => n.group === group).map((n) => (
                  <option key={n.key} value={n.key}>{n.name}</option>
                ))}
              </optgroup>
            ))}
          </select>
          {chosen?.value != null && (
            <p className="hint">In the drawing: {writeValue(chosen.value, kind, units)}</p>
          )}
          {checked && !chosen && <p className="field-error">Choose what you measured.</p>}
        </div>
        <div className="with-unit">
          <Field
            label="Value"
            autoComplete="off"
            firstFocus={first !== ''}
            placeholder={kind === 'length' && inUnit === 'ft' ? `32' 6"` : undefined}
            value={text}
            error={checked && !read.ok ? read.message : null}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="field">
            <label htmlFor={`${id}-unit`}>Unit</label>
            <select id={`${id}-unit`} value={inUnit} onChange={(e) => setUnit(e.target.value)}>
              {UNITS_OF[kind].map((u) => (
                <option key={u.value} value={u.value}>{u.label}</option>
              ))}
            </select>
          </div>
        </div>
        <Field
          label="Note"
          hint="How it was measured, such as: tape, measured twice"
          maxLength={500}
          value={note}
          error={checked && shortNote ? 'Write a few words about how it was measured.' : null}
          onChange={(e) => setNote(e.target.value)}
        />
        <p className="soft">Both numbers stand in the next report. The drawing is not changed.</p>
        <FormError message={problem} />
        <div className="buttons">
          <button type="submit" className="button dark" disabled={busy}>
            Save value
          </button>
          <button type="button" className="button plain" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  )
}
