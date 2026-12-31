import { useCallback, useState } from 'react'
import { useLocation } from 'react-router'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { WaitForPayment } from '../components/WaitForPayment.tsx'
import { openPayLink, payLink, type AskedFor } from './api.ts'
import { usePaying } from './usePaying.ts'
import { VisitorFrame, VisitorProblem } from './VisitorFrame.tsx'

/** A company asks for money: the link holds its private part after `#`. */
export function PayPage() {
  const token = useLocation().hash.slice(1)
  const { data, error, reload } = useLoad(useCallback((s: AbortSignal) => openPayLink(token, s), [token]))
  if (data) return <Pay key={token} token={token} asked={data} reload={reload} />
  if (error) return <VisitorProblem message={error.message} onRetry={error.unreachable ? reload : undefined} />
  return <p className="loading" role="status">Loading…</p>
}

function Pay({ token, asked, reload }: { token: string; asked: AskedFor; reload: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const pay = usePaying(token.slice(-12), asked.state === 'open', reload)

  async function start() {
    setBusy(true)
    setError(null)
    try {
      pay.go((await payLink(token)).url)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  const title = { open: 'Your payment', paid: 'Thank you, it is paid', refunded: 'This payment was refunded' }[asked.state]
  return (
    <VisitorFrame {...asked} title={title}>
      <div className="visitor-card">
        <dl className="facts">
          <div><dt>To</dt><dd>{asked.company}</dd></div>
          <div><dt>Amount</dt><dd>{asked.amount}</dd></div>
        </dl>
        {asked.state === 'open' && (pay.paying ? (
          <WaitForPayment late={pay.late} onNotPaid={pay.stop} />
        ) : (
          <button type="button" className="button brand" disabled={busy} onClick={() => void start()}>Pay {asked.amount}</button>
        ))}
        <FormError message={error} />
      </div>
    </VisitorFrame>
  )
}
