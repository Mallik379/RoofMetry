import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApiError } from '../api/client.ts'
import { eraseRequest, requestFile, startRequest, type CustomerRequest } from '../api/requests.ts'
import { asApiError } from '../api/useLoad.ts'
import { Ask } from '../components/Ask.tsx'
import { CopyButton } from '../components/CopyButton.tsx'
import { FormError } from '../components/Field.tsx'
import { MapsLink } from '../components/MapsLink.tsx'
import { formatChange } from '../dates.ts'
import { productWords } from '../products/names.ts'
import { PlacePhoto } from './PlacePhoto.tsx'
import { mayBePhoto, priceOf } from './words.ts'

/** One request, beside the list. */
export function RequestCard({ request: r, onErased }: { request: CustomerRequest; onErased: () => void }) {
  const navigate = useNavigate()
  const [kind, setKind] = useState<'photo' | 'drawing'>('drawing')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [erasing, setErasing] = useState(false)
  const unpaid = r.state === 'waiting_for_payment'
  const price = priceOf(r)

  async function start() {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const project = await startRequest(r.id, kind, unpaid)
      const choosePage = (project.image?.page_count ?? 1) > 1
      void navigate(`/projects/${project.id}${choosePage ? '/page' : ''}`)
    } catch (caught) {
      // A colleague was faster: then their project is the one to open.
      const project = caught instanceof ApiError && caught.code === 'already_started' ? caught.details?.project_id : null
      if (typeof project === 'string') return void navigate(`/projects/${project}`)
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  const facts: [string, React.ReactNode][] = [
    ['Address', r.address || null],
    ['Products', productWords(r.products)],
    ['Email', <a href={`mailto:${r.contact_email}`}>{r.contact_email}</a>],
    ['Phone', r.contact_phone && <a href={`tel:${r.contact_phone.replace(/[^+\d]/g, '')}`}>{r.contact_phone}</a>],
    ['Payment', price && (r.paid_at ? `Paid, ${price}` : unpaid ? `Waiting for ${price}` : price)],
    ['File', r.file_name && <a href={requestFile(r.id)} download>{r.file_name}</a>],
    ['Sent', formatChange(r.created_at)],
    ['Came from', r.came_from || null],
  ]
  return (
    <aside className="request-card" aria-label={`Request of ${r.contact_name}`}>
      <h2>{r.contact_name}</h2>
      {r.lon !== null && r.lat !== null && (
        <>
          <PlacePhoto request={r} />
          <p><MapsLink lon={r.lon} lat={r.lat} /></p>
        </>
      )}
      <dl className="facts">
        {facts.filter(([, value]) => value).map(([name, value]) => (
          <div key={name}><dt>{name}</dt><dd>{value}</dd></div>
        ))}
      </dl>
      {r.note && <blockquote>{r.note}</blockquote>}
      {!r.project_id && mayBePhoto(r.file_name) && (
        <fieldset className="kind">
          <legend>The file is a</legend>
          {(['drawing', 'photo'] as const).map((k) => (
            <label key={k}>
              <input type="radio" name="kind" checked={kind === k} onChange={() => setKind(k)} />
              {k === 'photo' ? 'Photo' : 'Drawing'}
            </label>
          ))}
        </fieldset>
      )}
      <FormError message={error} />
      {r.project_id ? (
        <Link to={`/projects/${r.project_id}`} className="button dark wide">Open project</Link>
      ) : (
        <>
          {unpaid && <p className="soft">The customer pays first at your company, and has not paid yet.</p>}
          <button type="button" className="button dark wide" disabled={busy} onClick={() => void start()}>
            {busy ? 'Starting…' : unpaid ? 'Start without payment' : 'Start measuring'}
          </button>
        </>
      )}
      <div className="buttons">
        <CopyButton text={r.follow_url}>Copy follow link</CopyButton>
        <button type="button" className="button plain" onClick={() => setErasing(true)}>Erase</button>
      </div>
      <p className="soft">With the follow link the customer sees where the request stands. Whoever has it can see that page.</p>
      {erasing && (
        <Ask
          title={`Erase the request of ${r.contact_name}?`}
          words={
            <>
              <p>Their name, email, phone, note{r.file_name && ' and file'} are erased for good, and the follow link ends.</p>
              {r.project_id && <p>The project stays, without the name of the customer. Its address stays too: delete the project as well if that should go.</p>}
            </>
          }
          yes="Erase" danger
          act={() => eraseRequest(r.id)}
          onNo={() => setErasing(false)}
          onDone={onErased}
        />
      )}
    </aside>
  )
}
