import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { CURRENCIES, getOrdering, saveOrdering, type Currency, type OrderingNow } from '../api/websites.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { Switch } from '../components/Switch.tsx'
import { readMoney, writeMoney } from '../money.ts'
import { ORDERABLE, type Orderable } from '../products/names.ts'

const PRODUCTS = Object.keys(ORDERABLE) as Orderable[]

export function PricesPage() {
  const { data, error, reload } = useLoad(getOrdering)
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  return (
    <div className="page">
      <h1>Prices</h1>
      {data ? <PricesForm first={data} /> : <p role="status">Loading…</p>}
    </div>
  )
}

function PricesForm({ first }: { first: OrderingNow }) {
  const [now, setNow] = useState(first)
  const [typed, setTyped] = useState(() =>
    Object.fromEntries(PRODUCTS.map((p) => {
      const price = first.prices[p]
      return [p, price ? writeMoney(price, first.currency) : '']
    })) as Record<Orderable, string>,
  )
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState('')
  const [noAccount, setNoAccount] = useState(false)
  const { state } = useAuth()
  const owner = state.kind === 'in' && state.me.user.role === 'owner'
  const change = (part: Partial<OrderingNow>) => {
    setSaved('')
    setNow({ ...now, ...part })
  }
  const bad = (p: Orderable) => typed[p].trim() !== '' && readMoney(typed[p], now.currency) === null
  const something = now.products.some((p) => p !== 'drawing')
  const free = now.products.filter((p) => !typed[p].trim())

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setChecked(true)
    setSaved('')
    if (!something || PRODUCTS.some(bad)) return
    setBusy(true)
    setError(null)
    setNoAccount(false)
    const { auto_confirm_allowed: _, ...ordering } = now
    try {
      const next = await saveOrdering({
        ...ordering,
        prices: Object.fromEntries(
          PRODUCTS.flatMap((p) => {
            const amount = readMoney(typed[p], now.currency)
            return amount === null ? [] : [[p, amount]]
          }),
        ),
      })
      setNow(next)
      setSaved('Saved. It counts for new requests.')
    } catch (caught) {
      const problem = asApiError(caught)
      setNoAccount(problem.code === 'no_payment_account')
      setError(problem.message)
    } finally {
      setBusy(false)
    }
  }

  const sign = new Intl.NumberFormat('en-US', { style: 'currency', currency: now.currency })
    .formatToParts(0).find((x) => x.type === 'currency')!.value
  return (
    <form className="website-page" noValidate onSubmit={(e) => void submit(e)}>
      <section className="stack" aria-labelledby="order">
        <h2 id="order">What customers can order</h2>
        <ul className="prices">
          {PRODUCTS.map((p) => (
            <li key={p}>
              <label>
                <input
                  type="checkbox" checked={now.products.includes(p)}
                  onChange={(e) =>
                    change({ products: e.target.checked ? PRODUCTS.filter((x) => x === p || now.products.includes(x)) : now.products.filter((x) => x !== p) })
                  }
                />
                {ORDERABLE[p]}
              </label>
              <span className="price">
                <span aria-hidden="true">{sign}</span>
                <input
                  inputMode="decimal" autoComplete="off" aria-label={`Price: ${ORDERABLE[p]}`} value={typed[p]}
                  aria-invalid={checked && bad(p) ? true : undefined}
                  onChange={(e) => { setSaved(''); setTyped({ ...typed, [p]: e.target.value }) }}
                />
              </span>
              {checked && bad(p) && <p className="field-error">Type an amount such as 30 or 30.50, or leave it empty.</p>}
            </li>
          ))}
        </ul>
        {checked && !something && <p className="field-error" role="alert">Choose at least one product besides the drawing.</p>}
        <div className="field narrow">
          <label htmlFor="currency">Currency</label>
          <select id="currency" value={now.currency} onChange={(e) => change({ currency: e.target.value as Currency })}>
            {Object.entries(CURRENCIES).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </div>
        <p className="soft">
          A new price counts for new requests only.
          {free.length > 0 && ' Without a price the customer sees “on request”, and you name the price yourself.'}
        </p>
      </section>
      <section className="stack" aria-labelledby="how">
        <h2 id="how">How ordering works</h2>
        <Switch label="Customers pay first" about="Work starts after the payment" on={now.customer_payment} onChange={(on) => change({ customer_payment: on })} />
        <Switch label="Customers may download reports" about="On their private page" on={now.customer_reports} onChange={(on) => change({ customer_reports: on })} />
        <Switch label="Prepare the drawing by itself" about="You only check and confirm" on={now.auto_prepare} onChange={(on) => change({ auto_prepare: on })} />
        <Switch
          label="Send results without a check" about="Marked “Automatic. Not checked by a person.”"
          on={now.auto_confirm} disabled={!now.auto_confirm_allowed && !now.auto_confirm} onChange={(on) => change({ auto_confirm: on })}
        />
        <p className={now.auto_confirm ? 'advice warning' : 'advice'}>
          {now.auto_confirm_allowed
            ? 'Then nobody of you looks at the roof before the customer gets the numbers. A wrong area or pitch reaches the customer in the name of your company. Roofs the app is not sure about still wait for you.'
            : 'Results without a check can only be switched on after the app was compared with roofs measured by hand. That has not happened yet.'}
        </p>
        <Field
          label="Email for new requests" type="email" maxLength={254} autoComplete="off" value={now.notify_email}
          hint="Left empty, the owners get them." onChange={(e) => change({ notify_email: e.target.value })}
        />
        <FormError message={error} />
        {noAccount && (owner
          ? <p><Link to="/settings/billing">Connect an account</Link></p>
          : <p>An owner of your company can connect one.</p>)}
        <button type="submit" className="button dark wide" disabled={busy}>Save</button>
        <p role="status">{saved}</p>
      </section>
    </form>
  )
}
