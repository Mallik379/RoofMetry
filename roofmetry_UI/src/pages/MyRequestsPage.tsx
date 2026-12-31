import { useState } from 'react'
import { Link, useLocation } from 'react-router'
import { myReport, myRequests, type MyProject, type MyRequest } from '../api/customers.ts'
import type { Product } from '../api/reports.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { WaitForPayment } from '../components/WaitForPayment.tsx'
import { useFormOpen } from '../customer/useFormOpen.ts'
import { formatDate } from '../dates.ts'
import { saveBlob } from '../download.ts'
import { formatMoney } from '../money.ts'
import { ORDERABLE, productWords } from '../products/names.ts'
import { payRequest } from '../visitors/api.ts'
import { usePaying } from '../visitors/usePaying.ts'

const STATES = {
  new: ['badge', 'Received'],
  waiting_for_payment: ['badge yellow', 'Waiting for payment'],
  in_work: ['badge', 'Being measured'],
  done: ['badge confirmed', 'Ready'],
} as const

export function MyRequestsPage() {
  const { data, error, reload } = useLoad(myRequests)
  const open = useFormOpen()
  const sent = (useLocation().state as { sent?: boolean } | null)?.sent
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  return (
    <div className="page">
      <div className="page-head">
        <h1>My requests</h1>
        {open && <Link to="/my-requests/new" className="button dark"><Icon name="plus" /> New request</Link>}
      </div>
      {sent && <p role="status" className="advice">Your request is sent. You get an email when it is ready.</p>}
      {!data && <p role="status">Loading…</p>}
      {data && data.requests.length === 0 && data.projects.length === 0 && (
        <p>You have no requests yet.{open && ' Start with “New request”.'}</p>
      )}
      {data && data.requests.length > 0 && (
        <div className="table-scroll">
          <table className="projects">
            <thead>
              <tr>
                <th scope="col">Building</th><th scope="col">Products</th>
                <th scope="col">Status</th><th scope="col" className="right">Report</th>
              </tr>
            </thead>
            <tbody>{data.requests.map((r) => <Row key={r.id} row={r} reload={reload} />)}</tbody>
          </table>
        </div>
      )}
      {data && data.projects.length > 0 && (
        <section aria-labelledby="shared">
          <h2 id="shared">Shared with you</h2>
          <div className="table-scroll">
            <table className="projects">
              <thead>
                <tr><th scope="col">Building</th><th scope="col">Status</th><th scope="col" className="right">Report</th></tr>
              </thead>
              <tbody>
                {data.projects.map((p: MyProject) => (
                  <tr key={p.id}>
                    <td className="strong">{p.address}</td>
                    <td><span className={p.ready ? 'badge confirmed' : 'badge'}>{p.ready ? 'Ready' : 'Being measured'}</span></td>
                    <td className="right"><Reports kind="projects" id={p.id} place={p.address} reports={p.reports} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  )
}

function Reports({ kind, id, place, reports }: { kind: 'requests' | 'projects'; id: string; place: string; reports: Product[] }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (reports.length === 0) return <span className="soft">Not ready yet</span>
  async function get(product: Product) {
    setBusy(true)
    setError(null)
    try {
      saveBlob(await myReport(kind, id, product), `${product}-report.pdf`)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <span className="buttons end">
        {reports.map((p) => (
          <button key={p} type="button" className="button plain" disabled={busy} onClick={() => void get(p)}>
            {reports.length === 1 ? 'Download PDF' : `${ORDERABLE[p]} (PDF)`}
            <span className="hidden"> of {place}</span>
          </button>
        ))}
      </span>
      <FormError message={error} />
    </>
  )
}

function Row({ row, reload }: { row: MyRequest; reload: () => void }) {
  const place = row.address || row.file_name || 'Your file'
  const { pathname } = new URL(row.follow_url)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const token = pathname.split('/').at(-1)!
  const pay = usePaying(token.slice(-12), row.can_pay, reload)
  const [badge, words] = STATES[row.state]

  async function start() {
    setBusy(true)
    setError(null)
    try {
      pay.go((await payRequest(token)).url)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  return (
    <tr>
      <td>
        <Link to={pathname} className="strong">{place}</Link>
        <br /><span className="soft">{formatDate(row.asked_on)}</span>
      </td>
      <td>{productWords(row.products)}</td>
      <td><span className={badge}>{words}</span></td>
      <td className="right">
        {row.can_pay && (
          pay.paying ? <WaitForPayment late={pay.late} onNotPaid={pay.stop} /> : (
            <button type="button" className="button plain" disabled={busy} onClick={() => void start()}>
              Pay {row.amount_minor !== null && row.currency ? formatMoney(row.amount_minor, row.currency) : ''}
              <span className="hidden"> for {place}</span>
            </button>
          )
        )}
        {row.state === 'done' && row.reports.length === 0 && <span>Ask {row.company}</span>}
        {(row.reports.length > 0 || (!row.can_pay && row.state !== 'done')) && (
          <Reports kind="requests" id={row.id} place={place} reports={row.reports} />
        )}
        <FormError message={error} />
      </td>
    </tr>
  )
}
