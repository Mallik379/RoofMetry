import { useCallback, useState } from 'react'
import { Link } from 'react-router'
import {
  buy, endPlan, getEntries, getOffers, getReceipts, PROVIDERS, receiptAddress, type Billing, type Entry, type Offers,
} from '../api/billing.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Ask } from '../components/Ask.tsx'
import { FormError } from '../components/Field.tsx'
import { WaitForPayment } from '../components/WaitForPayment.tsx'
import { formatChange, formatDate } from '../dates.ts'
import { ORDERABLE, type Orderable } from '../products/names.ts'
import { usePaying } from '../visitors/usePaying.ts'
import { credits, movement, newestPurchase, signed } from './words.ts'

const BEFORE = 'billing before'

/** Credits of the company: how many, what they cost, and where they went. */
export function Credits({ billing, reload }: { billing: Billing; reload: () => void }) {
  const offers = useLoad(getOffers)
  const first = useLoad(useCallback((s: AbortSignal) => getEntries(null, s), []))
  const receipts = useLoad(getReceipts)
  const all = () => { reload(); offers.reload(); first.reload(); receipts.reload() }
  return (
    <>
      <div className="website-page">
        <section aria-labelledby="left">
          <h2 id="left">Credits left</h2>
          <p className="big-number">{billing.balance.toLocaleString('en-US')}</p>
          <p className="soft">Credits are used when you confirm something for the first time. Corrections are free.</p>
        </section>
        <section aria-label="What each product costs">
          <dl className="facts">
            {Object.entries(billing.prices).map(([p, n]) => (
              <div key={p}><dt>{ORDERABLE[p as Orderable] ?? p}</dt><dd>{n === 0 ? 'Free' : credits(n)}</dd></div>
            ))}
            <div><dt>Second try or correction</dt><dd>Free</dd></div>
          </dl>
        </section>
      </div>
      {offers.data && first.data && <Shop offers={offers.data} entries={first.data.entries} reload={all} />}
      <FormError message={offers.error && !offers.data ? offers.error.message : null} />
      <section className="under-line" aria-labelledby="moves">
        <h2 id="moves">Movements</h2>
        <FormError message={first.error && !first.data ? first.error.message : null} />
        {first.data?.entries.length === 0 && <p className="soft">Nothing yet.</p>}
        {first.data && first.data.entries.length > 0 && (
          <Movements key={first.data.entries[0]!.id} first={first.data.entries} next={first.data.next_before} />
        )}
      </section>
      {receipts.data && receipts.data.length > 0 && (
        <section className="under-line" aria-labelledby="receipts">
          <h2 id="receipts">Receipts</h2>
          <div className="table-scroll">
            <table className="projects">
              <thead>
                <tr><th scope="col">Receipt</th><th scope="col">Date</th><th scope="col">Amount</th><th scope="col"><span className="hidden">Download</span></th></tr>
              </thead>
              <tbody>
                {receipts.data.map((r) => (
                  <tr key={r.payment_id}>
                    <td><span className="strong">{r.number}</span><br /><span className="soft">{credits(r.credits)}</span></td>
                    <td>{formatChange(r.paid_at)}</td>
                    <td>{r.amount} {r.refunded && <span className="badge">Refunded</span>}</td>
                    <td className="right"><a className="button plain" href={receiptAddress(r.payment_id)} download>PDF<span className="hidden"> of receipt {r.number}</span></a></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  )
}

function Movements({ first, next }: { first: Entry[]; next: number | null }) {
  const [entries, setEntries] = useState(first)
  const [before, setBefore] = useState(next)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function more() {
    setBusy(true)
    setError(null)
    try {
      const page = await getEntries(before)
      setEntries([...entries, ...page.entries])
      setBefore(page.next_before)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <div className="table-scroll">
        <table className="projects">
          <thead><tr><th scope="col">What</th><th scope="col">Date</th><th scope="col" className="right">Credits</th></tr></thead>
          <tbody>
            {entries.map((e) => {
              const [title, about] = movement(e)
              return (
                <tr key={e.id}>
                  <td>
                    {e.project_id ? <Link to={`/projects/${e.project_id}`} className="strong">{title}</Link> : <span className="strong">{title}</span>}
                    {about && <><br /><span className="soft">{about}</span></>}
                  </td>
                  <td>{formatChange(e.created_at)}</td>
                  <td className="right">{signed(e.delta)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <FormError message={error} />
      {before && <button type="button" className="button plain" disabled={busy} onClick={() => void more()}>Show older ones</button>}
    </>
  )
}

function Shop({ offers, entries, reload }: { offers: Offers; entries: Entry[]; reload: () => void }) {
  const newest = newestPurchase(entries)
  // What was there before they went to pay. Only a newer purchase ends the waiting.
  const [before] = useState(() => Number(sessionStorage.getItem(BEFORE) ?? newest))
  const pay = usePaying('billing', newest <= before, reload)
  const [provider, setProvider] = useState(offers.providers[0] ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ending, setEnding] = useState(false)
  const mine = offers.my_plan

  async function order(what: { pack: string } | { plan: string }) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const { url } = await buy(provider, what)
      sessionStorage.setItem(BEFORE, String(newest))
      pay.go(url)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  const plans = offers.plans.filter((p) => p.providers.includes(provider))
  return (
    <section className="under-line stack" aria-label="Buy credits">
      {pay.paying && <WaitForPayment late={pay.late} onNotPaid={pay.stop} />}
      {pay.arrived && <p className="advice" role="status"><strong>Your payment is confirmed.</strong> The credits are there.</p>}
      {mine && (
        <div className="advice stack">
          <p>
            <strong>Your plan: {mine.title}.</strong>{' '}
            {mine.status === 'past_due' && 'The last payment did not go through. Check your card at the payment service. '}
            {mine.period_end && (mine.ends_at_period_end
              ? `It ends on ${formatDate(mine.period_end)}. Your credits stay.`
              : `It goes on by itself on ${formatDate(mine.period_end)}.`)}
          </p>
          {!mine.ends_at_period_end && (
            <button type="button" className="button plain" onClick={() => setEnding(true)}>Cancel at the end of the period</button>
          )}
        </div>
      )}
      {!pay.paying && offers.providers.length > 0 && (
        <>
          {offers.providers.length > 1 && (
            <div className="field narrow">
              <label htmlFor="provider">Pay with</label>
              <select id="provider" value={provider} onChange={(e) => setProvider(e.target.value)}>
                {offers.providers.map((p) => <option key={p} value={p}>{PROVIDERS[p] ?? p}</option>)}
              </select>
            </div>
          )}
          {offers.packs.length > 0 && (
            <>
              <h2>Buy credits</h2>
              <ul className="offers">
                {offers.packs.map((p) => (
                  <li key={p.id}>
                    <strong>{credits(p.credits)}</strong><span>{p.price}</span>
                    <button type="button" className="button dark" disabled={busy} onClick={() => void order({ pack: p.id })}>
                      Buy<span className="hidden"> {credits(p.credits)} for {p.price}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
          {!mine && plans.length > 0 && (
            <>
              <h2>Choose a plan</h2>
              <ul className="offers">
                {plans.map((p) => (
                  <li key={p.id}>
                    <strong>{p.title}</strong>
                    <span>{credits(p.credits)} each {p.period}</span><span>{p.price} each {p.period}</span>
                    <button type="button" className="button dark" disabled={busy} onClick={() => void order({ plan: p.id })}>
                      Choose<span className="hidden"> the plan {p.title}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className="soft">You pay on the page of {PROVIDERS[provider] ?? provider}. We never see your card.</p>
        </>
      )}
      <FormError message={error} />
      {ending && mine && (
        <Ask
          title={`Cancel the plan ${mine.title}?`}
          words={`It runs until ${mine.period_end ? formatDate(mine.period_end) : 'the end of the paid period'}, and nothing is charged after that. Credits you have stay.`}
          yes="Cancel at the end of the period" no="Keep the plan" danger act={endPlan}
          onNo={() => setEnding(false)} onDone={() => { setEnding(false); reload() }}
        />
      )}
    </section>
  )
}
