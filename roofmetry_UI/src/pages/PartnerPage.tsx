import { useState, type FormEvent } from 'react'
import { addCompany, getCommissions, getPartner, type Partner, type ShareState } from '../api/partner.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { formatDate } from '../dates.ts'

const STATES: Record<ShareState, [name: string, badge: string]> = {
  due: ['Due to you', 'badge yellow'],
  settled: ['Settled', 'badge confirmed'],
  reversed: ['Ended by a refund', 'badge'],
  owed_back: ['To give back after a refund', 'badge red'],
}

/** Numbers and names of companies only. What a company measures is not shown to a partner. */
export function PartnerPage() {
  const partner = useLoad(getPartner)
  const shares = useLoad(getCommissions)
  const [adding, setAdding] = useState(false)
  const [added, setAdded] = useState<string | null>(null)
  if (partner.error && !partner.data) return <ProblemPage error={partner.error} onRetry={partner.reload} />
  if (!partner.data) return <p className="loading" role="status">Loading…</p>
  const { companies } = partner.data
  return (
    <div className="page">
      <div className="page-head">
        <h1>Companies you brought</h1>
        {!adding && (
          <button type="button" className="button dark" onClick={() => { setAdded(null); setAdding(true) }}>
            <Icon name="plus" /> Add a company
          </button>
        )}
      </div>
      {added && <p className="advice good" role="status">{added}</p>}
      {adding && (
        <AddCompany
          onClose={() => setAdding(false)}
          onAdded={(words) => { setAdding(false); setAdded(words); partner.reload() }}
        />
      )}
      <div className="website-page">
        <section aria-label="Companies">
          {companies.length === 0 ? (
            <p className="soft">There is no company yet. Add the first one: its owner gets an invite.</p>
          ) : (
            <div className="table-scroll">
              <table className="projects">
                <thead>
                  <tr>
                    <th scope="col">Company</th>
                    <th scope="col" className="right">Measurements in 30 days</th>
                    <th scope="col" className="right">In all</th>
                  </tr>
                </thead>
                <tbody>
                  {companies.map((c) => (
                    <tr key={c.id}>
                      <td><span className="strong">{c.name}</span><br /><span className="soft">Since {formatDate(c.since)}</span></td>
                      <td className="right">{c.measurements_30_days.toLocaleString('en-US')}</td>
                      <td className="right">{c.measurements.toLocaleString('en-US')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
        <section className="stack" aria-labelledby="commission">
          <Totals partner={partner.data} />
          <p className="advice">You see numbers only. Addresses, customers and results stay with each company.</p>
        </section>
      </div>
      <section className="under-line" aria-labelledby="each">
        <h2 id="each">Each commission</h2>
        <FormError message={shares.error && !shares.data ? shares.error.message : null} />
        {shares.data?.length === 0 && <p className="soft">Nothing yet. You get your share when a company you brought pays.</p>}
        {shares.data && shares.data.length > 0 && (
          <div className="table-scroll">
            <table className="projects">
              <thead>
                <tr><th scope="col">Company</th><th scope="col">Date</th><th scope="col">State</th><th scope="col" className="right">Amount</th></tr>
              </thead>
              <tbody>
                {shares.data.map((s, n) => (
                  <tr key={n}>
                    <td className="strong">{s.company ?? 'A closed company'}</td>
                    <td>{formatDate(s.day)}</td>
                    <td><span className={STATES[s.state][1]}>{STATES[s.state][0]}</span></td>
                    <td className="right">{s.amount}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

function Totals({ partner: { totals, share_percent } }: { partner: Partner }) {
  const of = (state: ShareState) => totals.filter((t) => t.state === state)
  const due = of('due')
  return (
    <>
      <div>
        <h2 id="commission">Due to you</h2>
        {/* Each currency on its own: they cannot be added up. */}
        {due.map((t) => <p key={t.currency} className="big-number">{t.amount}</p>)}
        {due.length === 0 && <p className="soft">Nothing at the moment.</p>}
      </div>
      <dl className="facts">
        {(['settled', 'owed_back', 'reversed'] as const).flatMap((state) =>
          of(state).map((t) => (
            <div key={state + t.currency}><dt>{STATES[state][0]}</dt><dd>{t.amount}</dd></div>
          )),
        )}
        <div><dt>Your share of new payments</dt><dd>{share_percent}%</dd></div>
      </dl>
    </>
  )
}

function AddCompany({ onAdded, onClose }: { onAdded: (words: string) => void; onClose: () => void }) {
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const made = await addCompany(name, email)
      onAdded(`${made.name} is added. The invite for ${email.trim()} is on its way; its link works for 7 days.`)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  return (
    <form className="form grey-box" aria-label="Add a company" onSubmit={(e) => void submit(e)}>
      <Field label="Name of the company" required autoFocus maxLength={120} autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
      <Field
        label="Email of its owner" required type="email" autoComplete="off" value={email}
        hint="They get an invite and choose their own password." onChange={(e) => setEmail(e.target.value)}
      />
      <FormError message={error} />
      <div className="buttons">
        <button type="submit" className="button dark" disabled={busy}>Add and send the invite</button>
        <button type="button" className="button plain" onClick={onClose}>Cancel</button>
      </div>
    </form>
  )
}
