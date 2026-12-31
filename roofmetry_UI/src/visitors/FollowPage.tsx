import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import type { Product } from '../api/reports.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { PhotoWithOutline } from '../components/PhotoWithOutline.tsx'
import { WaitForPayment } from '../components/WaitForPayment.tsx'
import { saveBlob } from '../download.ts'
import { formatChange } from '../dates.ts'
import { formatMoney } from '../money.ts'
import { ORDERABLE, productWords } from '../products/names.ts'
import { askForAccount, follow, followLogo, followPhoto, followReport, payRequest, type Followed } from './api.ts'
import { usePaying } from './usePaying.ts'
import { VisitorFrame, VisitorProblem } from './VisitorFrame.tsx'

const TITLES: Record<Followed['state'], string> = {
  new: 'We have your request',
  waiting_for_payment: 'Your request waits for its payment',
  in_work: 'Your roof is being measured',
  done: 'Your measurement is ready',
}

/** A file behind the private link, as an address for a picture. */
function usePicture(wanted: boolean, load: (signal: AbortSignal) => Promise<{ blob: Blob; headers: Headers }>) {
  const [picture, setPicture] = useState<{ url: string; by: string } | null>(null)
  useEffect(() => {
    if (!wanted) return
    const stop = new AbortController()
    let url = ''
    load(stop.signal).then(
      ({ blob, headers }) => {
        if (stop.signal.aborted) return
        url = URL.createObjectURL(blob)
        setPicture({ url, by: decodeURIComponent(headers.get('Photo-By') ?? '') })
      },
      () => {}, // the page is complete without it
    )
    return () => {
      stop.abort()
      URL.revokeObjectURL(url)
    }
  }, [wanted, load])
  return picture
}

export function FollowPage() {
  const token = useParams().token ?? ''
  const { data, error, reload } = useLoad(useCallback((s: AbortSignal) => follow(token, s), [token]))
  if (data) return <Follow key={token} token={token} seen={data} reload={reload} />
  if (error) return <VisitorProblem message={error.message} onRetry={error.unreachable ? reload : undefined} />
  return <p className="loading" role="status">Loading…</p>
}

function Follow({ token, seen, reload }: { token: string; seen: Followed; reload: () => void }) {
  const logo = usePicture(seen.logo, useCallback((s) => followLogo(token, s), [token]))
  const photo = usePicture(seen.photo, useCallback((s) => followPhoto(token, s), [token]))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const { state } = useAuth()
  const [mailed, setMailed] = useState(false)
  const pay = usePaying(token.slice(-12), seen.can_pay, reload)

  // It may stay open for hours: look again now and then.
  useEffect(() => {
    if (seen.state === 'done') return
    const again = setInterval(() => { if (!document.hidden) reload() }, 60_000)
    return () => clearInterval(again)
  }, [seen.state, reload])

  async function run(work: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await work()
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  const price = seen.amount_minor !== null && seen.currency ? formatMoney(seen.amount_minor, seen.currency) : null
  return (
    <VisitorFrame {...seen} logo={logo?.url} title={TITLES[seen.state]}>
      <p>{seen.address || seen.file_name}. {productWords(seen.products)}.</p>
      <div className="visitor-card two">
        <Steps seen={seen} price={price} />
        <div className="stack">
          {photo && (
            <PhotoWithOutline
              url={photo.url} by={photo.by} width={1200} height={1200} outline={seen.outline}
              label="Aerial photo with the building you chose"
            />
          )}
          {seen.automatic && <p className="advice">{seen.words}</p>}
          {seen.can_pay && (pay.paying ? (
            <WaitForPayment late={pay.late} onNotPaid={pay.stop} />
          ) : (
            <button
              type="button" className="button brand" disabled={busy}
              onClick={() => void run(async () => pay.go((await payRequest(token)).url))}
            >
              {price ? `Pay ${price}` : 'Pay'}
            </button>
          ))}
          {seen.reports.map((product) => (
            <Download key={product} product={product} busy={busy} onClick={() => void run(async () => {
              saveBlob((await followReport(token, product)).blob, `${product}-report.pdf`)
            })} />
          ))}
          {seen.state === 'done' && seen.reports.length === 0 && <p>Ask {seen.company} for the report.</p>}
          <FormError message={error} />
          <p className="soft">Keep this link private. Whoever has it can see this page.</p>
        </div>
      </div>
      {state.kind === 'in' && state.me.user.role === 'customer' ? (
        <p><Link to="/my-requests">Back to my requests</Link></p>
      ) : <section className="stack" aria-labelledby="account">
        <h2 id="account">All your requests in one place</h2>
        {mailed ? (
          <p role="status">We sent a link to the email address of this request. Open it to choose a password.</p>
        ) : (
          <p>
            With an account you see every request you sent to {seen.company}.{' '}
            <button
              type="button" className="link" disabled={busy}
              onClick={() => void run(async () => { await askForAccount(token); setMailed(true) })}
            >
              Send me a link to open one
            </button>
          </p>
        )}
      </section>}
    </VisitorFrame>
  )
}

const Download = ({ product, busy, onClick }: { product: Product; busy: boolean; onClick: () => void }) => (
  <button type="button" className="button plain" disabled={busy} onClick={onClick}>
    <Icon name="download" /> Download the report: {ORDERABLE[product].toLowerCase()} (PDF)
  </button>
)

/** Where it stands. The step that is going on now counts as done only when it is over. */
function Steps({ seen, price }: { seen: Followed; price: string | null }) {
  const over = seen.steps.map((s) => s.done && (s.name !== 'being_measured' || seen.state === 'done'))
  const now = over.indexOf(false)
  return (
    <ol className="follow-steps" aria-label="Where your request stands">
      {seen.steps.map((step, i) => {
        const when = step.at && formatChange(step.at)
        const about =
          step.name === 'received' ? when
          : step.name === 'paid' ? (step.done ? [when, price].filter(Boolean).join(', ') : price)
          : step.name === 'ready' ? (step.done ? when : 'You get an email')
          : over[i] ? null : seen.state === 'in_work' ? 'We are working on it' : i === now ? 'We start soon' : null
        return (
          <li key={step.name} className={over[i] ? 'over' : i === now ? 'now' : ''} aria-current={i === now ? 'step' : undefined}>
            <span className="mark" aria-hidden="true">{over[i] && <Icon name="check" />}</span>
            <span>
              <strong>{step.words}</strong>
              <span className="hidden">{over[i] ? ', done' : i === now ? ', now' : ', later'}</span>
              {about && <span className="soft">{about}</span>}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
