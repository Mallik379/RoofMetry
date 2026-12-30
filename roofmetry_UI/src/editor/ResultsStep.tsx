import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router'
import { confirmMeasurement, listMeasurements } from '../api/measurements.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Icon } from '../components/Icon.tsx'
import { formatChange } from '../dates.ts'
import { formatArea, formatSquares } from '../units.ts'
import { STEP_NAMES, useEditor, useTool } from './context.ts'
import { placeOfIssue, readWaste, stepOf, textOf, whyMissing } from './issues.ts'
import { BigArea, EstimatedNote, LengthsTable } from './Numbers.tsx'
import { Reports } from './Reports.tsx'
import { edgesOf } from './outline.ts'
import { Arrow, SectionLetter, SectionShape, TypedEdges } from './RoofLines.tsx'
import type { Issue } from './types.ts'

function Missing({ why }: { why: string }) {
  return (
    <>
      <span className="strong">Not available yet</span>
      <small className="soft">{why}</small>
    </>
  )
}

function WasteInput({ value, onChange }: { value: number; onChange: (pct: number) => void }) {
  const id = useId()
  const [text, setText] = useState(String(value))
  // Follow undo, but leave alone what is being typed.
  useEffect(() => setText((now) => (readWaste(now) === value ? now : String(value))), [value])
  const wrong = readWaste(text) === null
  return (
    <div className="field">
      <div className="waste">
        <label htmlFor={id}>Waste allowance</label>
        <input
          id={id}
          inputMode="decimal"
          autoComplete="off"
          value={text}
          aria-invalid={wrong || undefined}
          onChange={(e) => {
            setText(e.target.value)
            const read = readWaste(e.target.value)
            if (read !== null) onChange(read)
          }}
        />
        <span>%</span>
      </div>
      {wrong && <p className="field-error" role="alert">Type a number from 0 to 100.</p>}
    </div>
  )
}

export function ResultsStep() {
  const { project, store, state, viewer, layer, goTo } = useEditor()
  const { outline, result, save } = state
  const units = project.display_units
  const navigate = useNavigate()
  const history = useLoad(useCallback((s: AbortSignal) => listMeasurements(project.id, s), [project.id]))
  const [chosen, setChosen] = useState<Issue | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const leftToDo = useRef<HTMLHeadingElement>(null)
  const edges = useMemo(() => edgesOf(outline), [outline])
  useTool({ cursor: 'default' })

  const current = save === 'saved'
  const latest = history.data?.[0]
  const confirmed = state.status === 'confirmed' && current
  const totals = result?.totals
  const issues = result?.issues ?? []
  const blockers = issues.filter((i) => i.level === 'blocker')
  const warnings = issues.filter((i) => i.level === 'warning')
  const whyArea = whyMissing(totals?.area_m2, true, outline, result)
  const whyPlan = whyMissing(totals?.plan_area_m2, false, outline, result)

  function look(issue: Issue) {
    setChosen(issue)
    const place = placeOfIssue(issue, outline)
    if (place.length > 0) viewer.show(place)
  }

  async function confirm() {
    setBusy(true)
    setProblem(null)
    try {
      const made = await store.confirm((revision) => confirmMeasurement(project.id, revision))
      if (made) history.reload()
    } catch (error) {
      const known = asApiError(error)
      setProblem(
        known.code === 'not_ready'
          ? 'The server found something that is still open. Load the page again to see it.'
          : known.message,
      )
    } finally {
      setBusy(false)
    }
  }

  async function print() {
    // The print view shows what the server has, so everything must be there first.
    await store.saveNow()
    if (store.unsaved) return setProblem('The last change is not saved yet. Try again in a moment.')
    void navigate(`/projects/${project.id}/print`)
  }

  const list = (items: Issue[]) => (
    <ul className="issues">
      {items.map((issue, i) => {
        const step = stepOf(issue)
        const place = placeOfIssue(issue, outline).length > 0
        const text = textOf(issue, outline, result)
        return (
          <li key={`${issue.code} ${issue.section_id} ${issue.edge_key} ${i}`} className={issue.level}>
            {place ? (
              <button type="button" title="Show it on the image" onClick={() => look(issue)}>
                {text}
              </button>
            ) : (
              <span>{text}</span>
            )}
            {step && (
              <button type="button" className="go" onClick={() => goTo(step)}>
                Go to {STEP_NAMES[step]}
              </button>
            )}
          </li>
        )
      })}
    </ul>
  )

  return (
    <>
      {layer &&
        createPortal(
          <>
            {outline.sections.map((s) => (
              <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} selected={chosen?.section_id === s.id} />
            ))}
            <TypedEdges viewer={viewer} outline={outline} edges={edges} result={result} units={units} chosen={chosen?.edge_key} />
            {outline.sections.map((s) => (
              <g key={s.id}>
                <Arrow viewer={viewer} outline={outline} section={s} />
                <SectionLetter viewer={viewer} outline={outline} section={s} />
              </g>
            ))}
          </>,
          layer,
        )}
      {confirmed && latest && (
        <div className="advice good" role="status">
          <Icon name="check" size={20} />
          <div>
            <p className="strong">Version {latest.version} is confirmed</p>
            <p>{formatChange(latest.created_at)}</p>
          </div>
        </div>
      )}
      {!confirmed && latest && (
        <p className="advice" role="status">
          You changed the roof after confirming, so this is a new draft. Version {latest.version} stays
          as it was.
        </p>
      )}
      <div className={current ? '' : 'outdated'} aria-busy={!current}>
        {outline.draft === 'unchecked' && (
          <p className="badge yellow">First estimate, not checked yet</p>
        )}
        <h2 className="small">Roof area</h2>
        {whyArea ? <p className="stacked"><Missing why={whyArea} /></p> : <BigArea m2={totals!.area_m2!} units={units} />}
        {!current && <p className="soft">Calculating…</p>}
        <dl className="figures">
          <div>
            <dt>Flat area</dt>
            <dd>{whyPlan ? <Missing why={whyPlan} /> : formatArea(totals!.plan_area_m2!, units)}</dd>
          </div>
          <div>
            <dt>Squares</dt>
            <dd>{whyArea ? <Missing why={whyArea} /> : formatSquares(totals!.area_m2!)}</dd>
          </div>
          <div>
            <dt>With {outline.waste_pct}% waste</dt>
            <dd>{whyArea ? <Missing why={whyArea} /> : formatArea(totals!.area_with_waste_m2!, units)}</dd>
          </div>
        </dl>
      </div>
      <WasteInput
        value={outline.waste_pct}
        onChange={(waste_pct) =>
          store.change((o) => (o.waste_pct === waste_pct ? o : { ...o, waste_pct }), 'waste')
        }
      />
      {blockers.length > 0 && (
        <section>
          <h3 ref={leftToDo} tabIndex={-1}>
            Left to do
          </h3>
          {list(blockers)}
        </section>
      )}
      {warnings.length > 0 && (
        <section>
          <h3>Please check</h3>
          {list(warnings)}
        </section>
      )}
      {result && result.edges.length > 0 && (
        <section>
          <h3>Edge lengths</h3>
          {Object.values(totals!.lengths).some((t) => t.count > 0) ? (
            <LengthsTable result={result} units={units} />
          ) : (
            <p className="stacked">
              <Missing why="Edges get their type once pitch and direction are set." />
            </p>
          )}
        </section>
      )}
      {totals && totals.by_pitch.length > 0 && (
        <section>
          <h3>Area by pitch</h3>
          <table className="numbers">
            <tbody>
              {totals.by_pitch.map((p) => (
                <tr key={p.pitch12}>
                  <th scope="row">{p.pitch12}/12</th>
                  <td className="strong">{formatArea(p.area_m2, units)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {result && <EstimatedNote result={result} />}
      {problem && <p className="advice blocker" role="alert">{problem}</p>}
      {!confirmed && (
        <button
          type="button"
          className="button dark wide"
          disabled={busy || !current || !result?.can_confirm}
          onClick={() => void confirm()}
        >
          <Icon name="check" size={20} />
          {busy ? 'Confirming…' : 'Confirm measurement'}
        </button>
      )}
      <button type="button" className="button plain wide" disabled={outline.sections.length === 0} onClick={() => void print()}>
        Print view
      </button>
      {confirmed ? (
        <>
          <button type="button" className="button plain wide" onClick={() => goTo('draw')}>
            Edit the roof
          </button>
          <p className="soft">Any change starts a new draft. Confirmed versions stay as they are.</p>
        </>
      ) : (
        <p className="soft">
          {result?.can_confirm
            ? `Confirming saves version ${(latest?.version ?? 0) + 1}. You can still edit the roof later.`
            : 'You can confirm once everything under “Left to do” is settled.'}
        </p>
      )}
      <Reports
        projectId={project.id}
        latest={latest?.version ?? null}
        confirmed={confirmed}
        open={blockers.length}
        onShowOpen={() => leftToDo.current?.focus()}
      />
      {history.error && (
        <p className="advice" role="alert">
          The history could not be loaded.{' '}
          <button type="button" className="button plain" onClick={history.reload}>
            Try again
          </button>
        </p>
      )}
      {latest && (
        <section aria-label="History">
          <h3>History</h3>
          <ul className="versions">
            {history.data!.map((m, i) => (
              <li key={m.id}>
                <span>
                  <span className="strong">Version {m.version}</span>
                  {i === 0 && ' (latest)'}
                  <small className="soft">{formatChange(m.created_at)}</small>
                </span>
                <span className="strong">{formatArea(m.area_m2, units)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
