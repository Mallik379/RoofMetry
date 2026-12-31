import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { finishConnecting, getAccounts, getBilling } from '../api/billing.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Credits } from '../billing/Credits.tsx'
import { FromCustomers } from '../billing/FromCustomers.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'

export function BillingPage() {
  const billing = useLoad(getBilling)
  const accounts = useLoad(getAccounts)
  const error = billing.error ?? accounts.error
  if (error && !(billing.data && accounts.data)) {
    return <ProblemPage error={error} onRetry={() => { billing.reload(); accounts.reload() }} />
  }
  if (!billing.data || !accounts.data) return <p className="loading" role="status">Loading…</p>
  const payments = accounts.data.accounts.length + accounts.data.can_connect.length > 0
  return (
    <div className="page">
      <h1>{billing.data.enabled ? 'Billing' : 'Payments'}</h1>
      {billing.data.enabled && <Credits billing={billing.data} reload={billing.reload} />}
      {payments && <FromCustomers accounts={accounts.data} reload={accounts.reload} />}
      {!payments && !billing.data.enabled && <p>There is nothing to pay here. Everything is free.</p>}
    </div>
  )
}

/** Stripe sends the owner back here. Its code works once, so it is sent once. */
export function ConnectedPage() {
  const [search] = useSearchParams()
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const sent = useRef(false)
  const [code, state] = [search.get('code'), search.get('state')]
  useEffect(() => {
    if (sent.current || !code || !state) return
    sent.current = true
    finishConnecting(code, state).then(
      () => navigate('/settings/billing', { replace: true }),
      (caught: unknown) => setError(asApiError(caught).message),
    )
  }, [code, state, navigate])
  const refused = !code || !state
  return (
    <div className="page">
      <h1>Connect your account</h1>
      {refused || error ? (
        <>
          <p role="alert">{error ?? 'The account was not connected.'}</p>
          <p><Link to="/settings/billing">Back to payments</Link></p>
        </>
      ) : <p role="status">Connecting…</p>}
    </div>
  )
}
