/** The report for the customer: what is in it, make one, all versions, and other formats. */
import { useCallback, useId, useState } from 'react'
import { listMeasurements } from '../api/measurements.ts'
import {
  exportAddress, listReports, makeReport, reportAddress, type Product, type Report,
} from '../api/reports.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { formatChange } from '../dates.ts'
import { ShareWithCustomer } from '../projects/ShareWithCustomer.tsx'
import { useEditor, useTool } from './context.ts'
import { IssueList } from './IssueList.tsx'
import { isOutOfDate, nameOfReport, PRODUCT_NAMES, REASONS, wasteLevels } from './reportWords.ts'
import { ReportPreview } from './ReportPreview.tsx'
import { SidePhotos } from './SidePhotos.tsx'
import type { Issue } from './types.ts'
import { WholeRoof } from './WholeRoof.tsx'

export function ReportStep() {
  const { project, state, goTo } = useEditor()
  const { id } = project
  const history = useLoad(useCallback((s: AbortSignal) => listMeasurements(id, s), [id]))
  const list = useLoad(useCallback((s: AbortSignal) => listReports(id, s), [id]))
  const [chosen, setChosen] = useState<Issue | null>(null)
  const field = useId()
  const [typed, setTyped] = useState<string | null>(null)
  const [waste, setWaste] = useState<number | null>(null)
  const [left, setLeft] = useState<Product[]>([])
  const [shown, setShown] = useState<Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  useTool({ cursor: 'default' })

  const current = state.save === 'saved'
  const confirmed = state.status === 'confirmed' && current
  const latest = history.data?.[0]?.version ?? null
  const reports = list.data?.reports ?? []
  const ready = list.data?.products ?? []
  const products = ready.filter((p) => !left.includes(p))
  const highlighted = waste ?? state.outline.waste_pct
  const changed = history.data !== null && isOutOfDate(reports, latest, confirmed)
  const blockers = (state.result?.issues ?? []).filter((i) => i.level === 'blocker')

  async function make() {
    setBusy(true)
    setProblem(null)
    try {
      const customer = typed ?? list.data?.customer ?? ''
      // One PDF for each product, one after the other.
      for (const product of products) await makeReport(id, { product, customer, waste_pct: highlighted })
    } catch (error) {
      setProblem(asApiError(error).message)
    } finally {
      list.reload()
      setBusy(false)
    }
  }

  return (
    <>
      <WholeRoof edge={chosen?.edge_key} section={chosen?.section_id} />
      <h2>Report</h2>
      {changed ? (
        <p className="advice" role="status">
          The roof was changed after the last report, so that report is out of date.{' '}
          {confirmed ? 'Make a new one.' : 'Confirm the roof, then make a new one.'}
        </p>
      ) : (
        confirmed &&
        list.data?.new_site_values && (
          <p className="advice" role="status">
            There are new values from the site since the last report. Make a new one to show them.
          </p>
        )
      )}
      {!confirmed && (
        <>
          {!changed && <p className="soft">You can make the report once the roof is confirmed.</p>}
          {current && blockers.length > 0 && (
            <section aria-label="Still missing">
              <h3>{blockers.length === 1 ? 'One thing is' : `${blockers.length} things are`} still missing</h3>
              <IssueList issues={blockers} onLook={setChosen} />
            </section>
          )}
          {current && blockers.length === 0 && (
            <button type="button" className="button dark wide" onClick={() => goTo('results')}>
              Look at the results and confirm
            </button>
          )}
        </>
      )}
      {confirmed && list.data && (
        <>
          <fieldset className="in-report">
            <legend>In this report</legend>
            {ready.map((p) => (
              <label key={p}>
                <input
                  type="checkbox"
                  checked={!left.includes(p)}
                  onChange={(e) => setLeft(e.target.checked ? left.filter((x) => x !== p) : [...left, p])}
                />
                {PRODUCT_NAMES[p]}
              </label>
            ))}
            {ready.length > 1 && <p className="hint">Each one becomes its own PDF.</p>}
          </fieldset>
          <div className="field">
            <label htmlFor={`${field}-waste`}>Highlight waste</label>
            <select
              id={`${field}-waste`}
              value={highlighted}
              onChange={(e) => setWaste(Number(e.target.value))}
            >
              {wasteLevels(state.outline.waste_pct).map((level) => (
                <option key={level} value={level}>{level}%</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={field}>Prepared for (optional)</label>
            <textarea
              id={field}
              rows={3}
              maxLength={200}
              placeholder={'Name\nPhone\nEmail'}
              value={typed ?? list.data.customer}
              onChange={(e) => setTyped(e.target.value)}
            />
          </div>
          <SidePhotos projectId={id} />
          <button
            type="button"
            className="button dark wide"
            disabled={busy || products.length === 0}
            onClick={() => void make()}
          >
            {busy ? 'Making the report…' : 'Make PDF report'}
          </button>
          {products.length === 0 && <p className="soft">Choose what the report is about.</p>}
        </>
      )}
      {problem && <p className="advice blocker" role="alert">{problem}</p>}
      {(list.error ?? history.error) && (
        <p className="advice" role="alert">
          The reports could not be loaded.{' '}
          <button
            type="button"
            className="button plain"
            onClick={() => {
              list.reload()
              history.reload()
            }}
          >
            Try again
          </button>
        </p>
      )}
      {reports.length > 0 && (
        <section aria-label="Versions">
          <h3>Versions</h3>
          <ul className="versions">
            {reports.map((r) => (
              <li key={r.id}>
                <span>
                  <span className="strong">{nameOfReport(r)}</span>
                  <small className="soft">
                    {formatChange(r.created_at)}. {REASONS[r.reason]}
                    {r.reason === 'roof' && `, now version ${r.measurement_version}`}
                  </small>
                </span>
                <span className="buttons">
                  <button type="button" className="button plain" onClick={() => setShown(r)}>
                    Preview<span className="hidden"> {nameOfReport(r).toLowerCase()}</span>
                  </button>
                  <a className="button plain" href={reportAddress(r.id)} download>
                    Download<span className="hidden"> {nameOfReport(r).toLowerCase()}</span>
                  </a>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {latest !== null && (
        <section aria-label="Other formats">
          <h3>Other formats</h3>
          <p className="soft">The numbers of version {latest} of the roof, for other programs.</p>
          <div className="buttons">
            {(['csv', 'json', 'geojson', 'dxf'] as const)
              .filter((kind) => kind !== 'geojson' || project.location !== null)
              .map((kind) => (
                <a key={kind} className="button plain" href={exportAddress(id, kind, latest)} download>
                  {kind === 'geojson' ? 'GeoJSON' : kind.toUpperCase()}
                </a>
              ))}
          </div>
        </section>
      )}
      <ShareWithCustomer project={id} />
      {shown && <ReportPreview report={shown} onClose={() => setShown(null)} />}
    </>
  )
}
