import { useState } from 'react'
import { closeAlert, getClosedAlerts, type Alert, type Decision } from '../api/platform.ts'
import { asApiError, useLoad, type Load } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { FormError } from '../components/Field.tsx'
import { formatChange } from '../dates.ts'
import { checkName, factWords, isPayment } from './words.ts'

const DECISIONS: Record<Decision, { button: string; title: string; done: string }> = {
  noted: { button: 'Noted', title: 'Close this alert?', done: 'Noted' },
  approved: { button: 'Approve', title: 'Approve this payment?', done: 'Approved' },
  rejected: { button: 'Reject', title: 'Reject this payment?', done: 'Rejected' },
}

export function Alerts({ alerts, reload }: { alerts: Load<Alert[]>; reload: () => void }) {
  const [closing, setClosing] = useState<{ alert: Alert; decision: Decision } | null>(null)
  const [closed, setClosed] = useState(0) // how many were closed here: loads the list again
  return (
    <section className="under-line stack" aria-labelledby="alerts">
      <h2 id="alerts">Alerts</h2>
      <FormError message={alerts.error && !alerts.data ? alerts.error.message : null} />
      {alerts.data?.length === 0 && <p className="soft">Nothing is open.</p>}
      {alerts.data && alerts.data.length > 0 && (
        <ul className="alerts">
          {alerts.data.map((a) => (
            <li key={a.id}>
              <div>
                <h3>{checkName(a.source)}</h3>
                <p>{a.what}</p>
                <p className="soft">
                  Since {formatChange(a.since)}. Last seen: {formatChange(a.last_seen)}.
                  {a.works_again && ' Its check was fine after that.'}
                </p>
                <p><span className="strong">What to do:</span> {a.todo}</p>
                <Facts facts={a.facts} />
              </div>
              <div className="buttons">
                {(isPayment(a.source) ? ['approved', 'rejected', 'noted'] as const : ['noted'] as const).map((d) => (
                  <button key={d} type="button" className="button plain" onClick={() => setClosing({ alert: a, decision: d })}>
                    {DECISIONS[d].button}<span className="hidden">: {checkName(a.source)}</span>
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
      <Closed key={closed} />
      {closing && (
        <Close
          {...closing}
          onNo={() => setClosing(null)}
          onDone={() => { setClosing(null); setClosed(closed + 1); reload() }}
        />
      )}
    </section>
  )
}

function Facts({ facts }: { facts: Record<string, unknown> }) {
  const words = factWords(facts)
  if (words.length === 0) return null
  return (
    <details>
      <summary>Details</summary>
      <dl className="facts">
        {words.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
      </dl>
    </details>
  )
}

function Close({ alert, decision, onDone, onNo }: { alert: Alert; decision: Decision; onDone: () => void; onNo: () => void }) {
  const [note, setNote] = useState('')
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const { button, title } = DECISIONS[decision]
  async function submit() {
    setChecked(true)
    if (busy || !note.trim()) return
    setBusy(true)
    setError(null)
    try {
      await closeAlert(alert.id, decision, note)
      onDone()
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }
  const missing = checked && !note.trim()
  return (
    <Dialog title={title} onCancel={busy ? undefined : onNo}>
      <p>{checkName(alert.source)}: {alert.what}</p>
      <p className="soft">
        {isPayment(alert.source)
          ? 'This only writes down your decision. It moves no money and gives no credits: do that first.'
          : 'The same problem stays quiet for 7 days after this.'}
      </p>
      <form className="form" noValidate onSubmit={(e) => { e.preventDefault(); void submit() }}>
        <div className="field">
          <label htmlFor="alert-note">Note</label>
          <textarea
            id="alert-note" rows={3} maxLength={1000} data-first-focus value={note} onChange={(e) => setNote(e.target.value)}
            aria-invalid={missing || undefined} aria-describedby={missing ? 'alert-note-error' : undefined}
          />
          {missing && <p className="field-error" id="alert-note-error">Write what you found or did.</p>}
        </div>
        <FormError message={error} />
        <div className="buttons">
          <button type="submit" className="button dark" disabled={busy}>{button}</button>
          <button type="button" className="button plain" disabled={busy} onClick={onNo}>Leave it open</button>
        </div>
      </form>
    </Dialog>
  )
}

/** Loaded only when somebody opens it. */
function Closed() {
  const [open, setOpen] = useState(false)
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Closed alerts</summary>
      {open && <ClosedList />}
    </details>
  )
}

function ClosedList() {
  const { data, error } = useLoad(getClosedAlerts)
  if (error && !data) return <FormError message={error.message} />
  if (!data) return <p role="status">Loading…</p>
  if (data.length === 0) return <p className="soft">None yet.</p>
  return (
    <ul className="alerts">
      {data.map((a) => (
        <li key={a.id}>
          <div>
            <h3>{checkName(a.source)}</h3>
            <p>{a.what}</p>
            <p className="soft">{a.decision && DECISIONS[a.decision].done}, {formatChange(a.closed_at!)}: {a.note}</p>
          </div>
        </li>
      ))}
    </ul>
  )
}
