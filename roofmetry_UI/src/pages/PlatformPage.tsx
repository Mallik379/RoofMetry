import { useCallback } from 'react'
import { Link } from 'react-router'
import { getAlerts, getChecks, getOverview, getSources, type Overview } from '../api/platform.ts'
import { useLoad } from '../api/useLoad.ts'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { Alerts } from '../platform/Alerts.tsx'
import { Checks, Sources } from '../platform/Checks.tsx'

/** For the people who run the app. The server refuses everybody else. */
export function PlatformPage() {
  const overview = useLoad(getOverview)
  if (overview.error?.code === 'two_step_needed') {
    return (
      <div className="page">
        <h1>Platform</h1>
        <p role="alert">{overview.error.message}</p>
        <p><Link to="/account">Open your account</Link></p>
      </div>
    )
  }
  if (overview.error && !overview.data) return <ProblemPage error={overview.error} onRetry={overview.reload} />
  if (!overview.data) return <p className="loading" role="status">Loading…</p>
  return <Parts overview={overview.data} again={overview.reload} />
}

function Parts({ overview, again }: { overview: Overview; again: () => void }) {
  const alerts = useLoad(getAlerts)
  const sources = useLoad(getSources)
  const checks = useLoad(getChecks)
  const [one, two, three] = [alerts.reload, sources.reload, checks.reload]
  const all = useCallback(() => { again(); one(); two(); three() }, [again, one, two, three])
  return (
    <div className="page">
      <h1>Platform</h1>
      {!overview.worker_running && (
        <p className="advice warning" role="alert">
          The worker is not running: no check ran for 30 minutes. Projects, emails and exports wait. Start it, or look at its log.
        </p>
      )}
      <Numbers {...overview} />
      <Alerts alerts={alerts} reload={() => { again(); one() }} />
      {sources.data && <Sources sources={sources.data} />}
      {checks.data && <Checks checks={checks.data} reload={all} />}
      {(sources.error || checks.error) && !(sources.data && checks.data) && (
        <p role="alert">The checks could not be loaded. <button type="button" className="link" onClick={all}>Try again</button></p>
      )}
    </div>
  )
}

function Numbers(o: Overview) {
  const rows: [number, string, string?][] = [
    [o.companies.all, 'companies', `${o.companies.last_30_days} new in 30 days`],
    [o.measurements.last_30_days, 'measurements in 30 days', `${o.measurements.all} in all`],
    [o.requests.last_30_days, 'requests in 30 days', `${o.requests.all} in all`],
    [o.preparing, 'projects being prepared', o.preparing ? `the longest for ${o.waiting_minutes} minutes` : undefined],
    [o.failed_24_hours, 'failed in 24 hours'],
    [o.emails_waiting, 'emails waiting'],
    [o.webhooks_waiting, 'webhooks waiting'],
    [o.open_alerts, 'open alerts'],
  ]
  return (
    <ul className="platform-numbers" aria-label="Numbers">
      {rows.map(([n, what, more]) => (
        <li key={what}>
          <span className="number">{n.toLocaleString('en-US')}</span> <span>{what}</span>
          {more && <> <span className="soft">{more}</span></>}
        </li>
      ))}
    </ul>
  )
}
