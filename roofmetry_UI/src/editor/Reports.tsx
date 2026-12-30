/** The PDF report for the customer: who it is for, make one, and all versions. */
import { useCallback, useId, useState } from 'react'
import { listReports, makeReport, reportAddress, type Report } from '../api/reports.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { formatChange } from '../dates.ts'
import { ReportPreview } from './ReportPreview.tsx'
import { SidePhotos } from './SidePhotos.tsx'

interface Props {
  projectId: string
  /** The newest confirmed version, or null when there is none. */
  latest: number | null
  /** The roof as it is now is confirmed. */
  confirmed: boolean
  /** How many things are still in the way of confirming. */
  open: number
  onShowOpen: () => void
}

export function Reports({ projectId, latest, confirmed, open, onShowOpen }: Props) {
  const list = useLoad(useCallback((s: AbortSignal) => listReports(projectId, s), [projectId]))
  const field = useId()
  const [typed, setTyped] = useState<string | null>(null)
  const [shown, setShown] = useState<Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const reports = list.data?.reports ?? []
  const newest = reports[0]
  const old = newest !== undefined && (!confirmed || newest.measurement_version !== latest)

  async function make() {
    setBusy(true)
    setProblem(null)
    try {
      await makeReport(projectId, typed ?? list.data?.customer ?? '')
      list.reload()
    } catch (error) {
      setProblem(asApiError(error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Report">
      <h3>PDF report</h3>
      {old && (
        <p className="advice" role="status">
          The roof was changed after the last report, so that report is out of date.{' '}
          {confirmed ? 'Make a new one.' : 'Confirm the roof, then make a new one.'}
        </p>
      )}
      {!confirmed && !old && <p className="soft">You can make the report once the roof is confirmed.</p>}
      {!confirmed && open > 0 && (
        <p>
          {open === 1 ? 'One thing is' : `${open} things are`} still missing.{' '}
          <button type="button" className="link" onClick={onShowOpen}>
            Show what is missing
          </button>
        </p>
      )}
      {confirmed && list.data && (
        <>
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
          <SidePhotos projectId={projectId} />
          <button type="button" className="button dark wide" disabled={busy} onClick={() => void make()}>
            {busy ? 'Making the report…' : 'Make PDF report'}
          </button>
        </>
      )}
      {problem && <p className="advice blocker" role="alert">{problem}</p>}
      {list.error && (
        <p className="advice" role="alert">
          The reports could not be loaded.{' '}
          <button type="button" className="button plain" onClick={list.reload}>
            Try again
          </button>
        </p>
      )}
      {reports.length > 0 && (
        <ul className="versions">
          {reports.map((r) => (
            <li key={r.id}>
              <span>
                <span className="strong">Report {r.version}</span>
                <small className="soft">
                  {formatChange(r.created_at)}, from version {r.measurement_version} of the roof
                </small>
              </span>
              <span className="buttons">
                <button type="button" className="button plain" onClick={() => setShown(r)}>
                  Preview<span className="hidden"> report {r.version}</span>
                </button>
                <a className="button plain" href={reportAddress(r.id)} download>
                  Download<span className="hidden"> report {r.version}</span>
                </a>
              </span>
            </li>
          ))}
        </ul>
      )}
      {shown && <ReportPreview report={shown} onClose={() => setShown(null)} />}
    </section>
  )
}
