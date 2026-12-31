import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import {
  askForMoney, disconnect, getCustomerPayments, PROVIDERS, startConnecting, withdraw, type Accounts, type CustomerPayment,
} from '../api/billing.ts'
import { listProjects } from '../api/projects.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { CURRENCIES, type Currency } from '../api/websites.ts'
import { Ask } from '../components/Ask.tsx'
import { CopyButton } from '../components/CopyButton.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { formatChange } from '../dates.ts'
import { readMoney } from '../money.ts'

const STATES = {
  pending: ['badge', 'Not paid yet'],
  paid: ['badge confirmed', 'Paid'],
  failed: ['badge', 'Withdrawn'],
  refunded: ['badge yellow', 'Refunded'],
} as const

/** Money that goes straight from the customers to the company's own account. */
export function FromCustomers({ accounts, reload }: { accounts: Accounts; reload: () => void }) {
  const payments = useLoad(getCustomerPayments)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ending, setEnding] = useState<string | null>(null)
  const [stopping, setStopping] = useState<CustomerPayment | null>(null)
  const connected = accounts.accounts
  const open = accounts.can_connect.filter((p) => !connected.some((a) => a.provider === p))

  async function connect() {
    setBusy(true)
    setError(null)
    try {
      location.assign((await startConnecting()).url)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  return (
    <section className="under-line stack" aria-labelledby="from-customers">
      <h2 id="from-customers">Payments from your customers</h2>
      <p className="soft">The money goes straight to your own account.</p>
      {connected.map((a) => (
        <p key={a.provider} className="account-line">
          <span className="strong">{PROVIDERS[a.provider] ?? a.provider}</span>
          <span className="badge confirmed">Connected</span>
          <span className="soft">{a.account}</span>
          <button type="button" className="button plain" onClick={() => setEnding(a.provider)}>Disconnect</button>
        </p>
      ))}
      {open.map((p) => (
        <div key={p}>
          <button type="button" className="button dark" disabled={busy} onClick={() => void connect()}>Connect {PROVIDERS[p] ?? p}</button>
        </div>
      ))}
      <FormError message={error} />
      {connected.length > 0 && <SendLink onSent={payments.reload} />}
      <FormError message={payments.error && !payments.data ? payments.error.message : null} />
      {payments.data && payments.data.length > 0 && (
        <div className="table-scroll">
          <table className="projects">
            <thead>
              <tr><th scope="col">Amount</th><th scope="col">For</th><th scope="col">State</th><th scope="col"><span className="hidden">Link</span></th></tr>
            </thead>
            <tbody>
              {payments.data.map((p) => (
                <tr key={p.id}>
                  <td className="strong">{p.amount}</td>
                  <td>
                    {p.request_id ? <Link to={`/requests/${p.request_id}`}>A request</Link>
                      : p.project_id ? <Link to={`/projects/${p.project_id}`}>A project</Link> : 'Deleted'}
                    <br /><span className="soft">{formatChange(p.created_at)}</span>
                  </td>
                  <td>
                    <span className={STATES[p.status][0]}>{STATES[p.status][1]}</span>
                    {p.paid_at && <><br /><span className="soft">{formatChange(p.paid_at)}</span></>}
                  </td>
                  <td className="right">
                    <span className="buttons end">
                      {p.link && <CopyButton text={p.link}>Copy link</CopyButton>}
                      {p.link && p.project_id && !p.request_id && (
                        <button type="button" className="button plain" onClick={() => setStopping(p)}>Withdraw</button>
                      )}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {ending && (
        <Ask
          title={`Disconnect ${PROVIDERS[ending] ?? ending}?`}
          words="Customers cannot pay you here any more, and open payment links stop working. Money you received stays in your account."
          yes="Disconnect" danger act={() => disconnect(ending)}
          onNo={() => setEnding(null)} onDone={() => { setEnding(null); reload() }}
        />
      )}
      {stopping && (
        <Ask
          title={`Withdraw the link for ${stopping.amount}?`} words="The customer cannot pay with this link any more."
          yes="Withdraw" danger act={() => withdraw(stopping.id)}
          onNo={() => setStopping(null)} onDone={() => { setStopping(null); payments.reload() }}
        />
      )}
    </section>
  )
}

function SendLink({ onSent }: { onSent: () => void }) {
  const projects = useLoad(listProjects)
  const [open, setOpen] = useState(false)
  const [project, setProject] = useState('')
  const [amount, setAmount] = useState('')
  const [currency, setCurrency] = useState<Currency>('USD')
  const [email, setEmail] = useState('')
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [made, setMade] = useState<{ link: string; words: string } | null>(null)
  const minor = readMoney(amount, currency)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setChecked(true)
    if (busy || minor === null || !project) return
    setBusy(true)
    setError(null)
    try {
      const { link } = await askForMoney(project, { amount_minor: minor, currency, email })
      setMade({ link: link!, words: email.trim() ? `The link is on its way to ${email.trim()}.` : 'The link is ready. Send it to your customer.' })
      setOpen(false)
      setAmount('')
      setEmail('')
      setChecked(false)
      onSent()
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      {made && <div className="advice stack"><p role="status">{made.words}</p><CopyButton text={made.link}>Copy the new link</CopyButton></div>}
      {!open ? (
        <div><button type="button" className="button plain" onClick={() => { setMade(null); setOpen(true) }}>Send a payment link</button></div>
      ) : (
        <form className="form grey-box" noValidate aria-label="Send a payment link" onSubmit={(e) => void submit(e)}>
          <div className="field">
            <label htmlFor="pay-project">Project</label>
            <select id="pay-project" value={project} onChange={(e) => setProject(e.target.value)}>
              <option value="">Choose…</option>
              {projects.data?.map((p) => <option key={p.id} value={p.id}>{p.name}{p.address && p.address !== p.name ? `, ${p.address}` : ''}</option>)}
            </select>
            {checked && !project && <p className="field-error">Choose the project it is for.</p>}
          </div>
          <Field
            label="Amount" inputMode="decimal" autoComplete="off" value={amount} onChange={(e) => setAmount(e.target.value)}
            error={checked && minor === null ? 'Type an amount such as 120 or 120.50.' : null}
          />
          <div className="field">
            <label htmlFor="pay-currency">Currency</label>
            <select id="pay-currency" value={currency} onChange={(e) => setCurrency(e.target.value as Currency)}>
              {Object.entries(CURRENCIES).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
          </div>
          <Field
            label="Email of the customer" optional type="email" autoComplete="off" value={email}
            hint="Without it you copy the link and send it yourself." onChange={(e) => setEmail(e.target.value)}
          />
          <FormError message={error} />
          <div className="buttons">
            <button type="submit" className="button dark" disabled={busy}>Make the link</button>
            <button type="button" className="button plain" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </form>
      )}
    </>
  )
}
