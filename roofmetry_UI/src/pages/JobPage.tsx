import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError } from '../api/client.ts'
import { deleteJob, getJob, makeJobReport, takeOut, type Job, type JobBuilding } from '../api/jobs.ts'
import { reportAddress } from '../api/reports.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { formatChange } from '../dates.ts'
import { BigArea } from '../editor/Numbers.tsx'
import { reportWords, stateWords } from '../jobs/jobs.ts'
import { RoofShape } from '../jobs/RoofShape.tsx'
import type { Start } from '../projects/start.ts'
import { formatArea, formatSquares, type Units } from '../units.ts'

const ASK_EVERY_MS = 5000

function Row({ building, units, onTakeOut }: { building: JobBuilding; units: Units; onTakeOut: () => void }) {
  const { state, area_m2, draft_area_m2 } = building
  return (
    <tr>
      <td>
        <div className="project-name">
          <span className="project-kind"><RoofShape shape={building.shape} /></span>
          <Link to={`/projects/${building.project_id}`}>{building.label}</Link>
        </div>
      </td>
      <td>
        <span className={state === 'confirmed' ? 'badge confirmed' : state === 'preparing' ? 'badge' : 'badge yellow'}>
          {stateWords(building)}
        </span>
        {state === 'failed' && building.note && <p className="soft">{building.note}</p>}
      </td>
      <td className="right">
        {area_m2 !== null ? (
          <span className="strong">{formatArea(area_m2, units)}</span>
        ) : draft_area_m2 !== null ? (
          <>{formatArea(draft_area_m2, units)}<br /><small className="soft">Not confirmed</small></>
        ) : (
          'Not available yet'
        )}
      </td>
      <td className="right">
        <button
          type="button" className="icon-button" aria-label={`Take ${building.label} out of the job`}
          title="Take it out of the job" onClick={onTakeOut}
        >
          <Icon name="close" />
        </button>
      </td>
    </tr>
  )
}

export function JobPage() {
  const { id = '' } = useParams()
  const { data, error, loading, reload } = useLoad(useCallback((s: AbortSignal) => getJob(id, s), [id]))
  const preparing = data?.items.some((b) => b.state === 'preparing') ?? false
  useEffect(() => {
    if (!preparing || loading) return
    const timer = setTimeout(reload, ASK_EVERY_MS)
    return () => clearTimeout(timer)
  }, [preparing, loading, reload])
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  if (!data) return <p className="loading">Loading…</p>
  return <JobView job={data} reload={reload} />
}

function JobView({ job, reload }: { job: Job; reload: () => void }) {
  const navigate = useNavigate()
  const units = job.display_units
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [asking, setAsking] = useState<JobBuilding | 'job' | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const start: Partial<Start> = {
    how: 'several', address: job.address, units,
    job: { id: job.id, name: job.name, labels: job.items.map((b) => b.label) },
  }

  async function report() {
    setBusy(true)
    setProblem(null)
    try {
      await makeJobReport(job.id)
    } catch (caught) {
      setProblem(asApiError(caught).message)
    } finally {
      reload() // also when it was refused: a building may have changed meanwhile
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <div className="job-head">
        <h1 ref={heading} tabIndex={-1}>{job.name}</h1>
        <Link to="/projects/new" state={{ start }} className="button plain"><Icon name="plus" /> Add a building</Link>
      </div>
      <p className="soft">
        {job.buildings === 1 ? '1 building' : `${job.buildings} buildings`}
        {job.address && ` at ${job.address}`}. Each is measured by itself, so one difficult roof does
        not hold up the others.
      </p>
      <div className="job">
        <div className="table-scroll">
          <table className="projects">
            <thead>
              <tr>
                <th scope="col">Building</th>
                <th scope="col">Status</th>
                <th scope="col" className="right">Roof area</th>
                <th scope="col"><span className="hidden">Take out</span></th>
              </tr>
            </thead>
            <tbody>
              {job.items.map((b) => (
                <Row key={b.project_id} building={b} units={units} onTakeOut={() => setAsking(b)} />
              ))}
            </tbody>
          </table>
        </div>
        <aside className="job-totals" aria-label="Totals">
          <h2>Confirmed so far</h2>
          <BigArea m2={job.area_m2} units={units} />
          <table className="numbers">
            <tbody>
              <tr><th scope="row">Buildings ready</th><td className="strong">{job.confirmed} of {job.buildings}</td></tr>
              <tr><th scope="row">Squares</th><td className="strong">{formatSquares(job.area_m2)}</td></tr>
              <tr>
                <th scope="row">{job.waste_pct === null ? 'With the waste of each building' : `With ${job.waste_pct}% waste`}</th>
                <td className="strong">{formatArea(job.area_with_waste_m2, units)}</td>
              </tr>
            </tbody>
          </table>
          <p className="advice">{reportWords(job.items)}</p>
          <button
            type="button" className="button dark wide" disabled={busy || job.confirmed === 0}
            onClick={() => void report()}
          >
            {busy ? 'Making the report…' : 'Make combined report'}
          </button>
          <FormError message={problem} />
          {job.reports.length > 0 && (
            <section aria-label="Reports">
              <h3>Reports</h3>
              <ul className="versions">
                {job.reports.map((r) => (
                  <li key={r.id}>
                    <span>
                      <span className="strong">Report {r.version}</span>
                      <small className="soft">{formatChange(r.created_at)}</small>
                    </span>
                    <a className="button plain" href={reportAddress(r.id)} download>
                      Download<span className="hidden"> report {r.version}</span>
                    </a>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <button type="button" className="link" onClick={() => setAsking('job')}>Delete this job</button>
        </aside>
      </div>
      {asking && (
        <Ask
          title={asking === 'job' ? `Delete “${job.name}”?` : `Take ${asking.label} out of the job?`}
          words={
            asking === 'job'
              ? `All ${job.buildings} buildings with their photos, drawings and measurements are deleted for good.`
              : 'It stays in your list of projects. Only this job no longer counts it.'
          }
          yes={asking === 'job' ? 'Delete the job' : 'Take it out'}
          danger={asking === 'job'}
          onNo={() => setAsking(null)}
          act={() => (asking === 'job' ? deleteJob(job.id) : takeOut(job.id, asking.project_id))}
          onDone={() => {
            if (asking === 'job') return void navigate('/projects', { replace: true })
            setAsking(null)
            reload()
            heading.current?.focus()
          }}
        />
      )}
    </div>
  )
}

function Ask({ title, words, yes, danger, act, onDone, onNo }: {
  title: string
  words: string
  yes: string
  danger: boolean
  act: () => Promise<unknown>
  onDone: () => void
  onNo: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function go() {
    setBusy(true)
    setError(null)
    try {
      await act()
    } catch (caught) {
      // Somebody else was faster: it is gone, as wanted.
      if (!(caught instanceof ApiError && caught.status === 404)) {
        setError(asApiError(caught).message)
        return setBusy(false)
      }
    }
    onDone()
  }
  return (
    <Dialog title={title} onCancel={busy ? undefined : onNo}>
      <p>{words}</p>
      <FormError message={error} />
      <div className="buttons">
        <button type="button" className={danger ? 'button danger' : 'button dark'} disabled={busy} onClick={() => void go()}>{yes}</button>
        <button type="button" className="button plain" disabled={busy} data-first-focus onClick={onNo}>Keep it</button>
      </div>
    </Dialog>
  )
}
