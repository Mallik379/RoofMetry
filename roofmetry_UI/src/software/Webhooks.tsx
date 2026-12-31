import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  addWebhook, listDeliveries, listWebhooks, removeWebhook, sendAgain, sendTest, switchWebhook,
  type Delivery, type Webhook,
} from '../api/keys.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Ask } from '../components/Ask.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { formatChange } from '../dates.ts'

const EVENTS: Record<string, string> = {
  'project.needs_review': 'A drawing is ready to check',
  'measurement.confirmed': 'Measurement confirmed',
  'project.failed': 'A drawing could not be prepared',
  'group.finished': 'All buildings of a job confirmed',
  'request.created': 'Request created',
  test: 'Test',
}

const TRIES = 6

function state(d: Delivery): [string, string] {
  if (d.status === 'sent') return ['badge confirmed', 'Delivered']
  if (d.status === 'failed') return ['badge red', 'Not delivered']
  return d.attempts === 0 ? ['badge', 'On its way'] : ['badge red', `${d.attempts} of ${TRIES} tries failed`]
}

export function Webhooks({ closed, onSecret }: { closed: boolean; onSecret: (secret: string) => void }) {
  const { data, error, reload } = useLoad(listWebhooks)
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [removing, setRemoving] = useState<Webhook | null>(null)

  async function add(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setProblem(null)
    try {
      onSecret((await addWebhook(url)).secret)
      setUrl('')
      reload()
    } catch (caught) {
      setProblem(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="under-line" aria-labelledby="webhooks">
      <h2 id="webhooks">Webhooks</h2>
      <p className="soft">Your own software hears at once when something happens, for example when a measurement is confirmed.</p>
      <FormError message={error && !data ? error.message : null} />
      {data?.map((w) => <Address key={w.id} webhook={w} onChanged={reload} onRemove={() => setRemoving(w)} />)}
      {!closed && (
        <form className="find-line" noValidate onSubmit={(e) => void add(e)}>
          <Field
            label="Add an address" type="url" placeholder="https://" autoComplete="off" maxLength={1000}
            value={url} onChange={(e) => setUrl(e.target.value)}
          />
          <button type="submit" className="button plain" disabled={busy}>Add</button>
        </form>
      )}
      <FormError message={problem} />
      {removing && (
        <Ask
          title="Remove this address?"
          words={`${removing.url} hears nothing any more. The list of its messages is removed too.`}
          yes="Remove the address" danger act={() => removeWebhook(removing.id)}
          onNo={() => setRemoving(null)} onDone={() => { setRemoving(null); reload() }}
        />
      )}
    </section>
  )
}

function Address({ webhook, onChanged, onRemove }: { webhook: Webhook; onChanged: () => void; onRemove: () => void }) {
  const { id, url, disabled } = webhook
  const { data, reload } = useLoad(useCallback((s: AbortSignal) => listDeliveries(id, s), [id]))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const waiting = !disabled && (data?.some((d) => d.status === 'queued' && d.attempts === 0) ?? false)
  useEffect(() => {
    if (!waiting) return
    const again = setInterval(reload, 2000)
    return () => clearInterval(again)
  }, [waiting, reload])

  async function run(work: () => Promise<unknown>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await work()
      reload()
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="webhook" aria-label={url}>
      <div className="webhook-head">
        <span className="strong">{url}</span>
        {disabled && <span className="badge">Switched off</span>}
        <span className="buttons">
          {!disabled && <button type="button" className="button plain" disabled={busy} onClick={() => void run(() => sendTest(id))}>Send test</button>}
          <button
            type="button" className="button plain" disabled={busy}
            onClick={() => void run(async () => { await switchWebhook(id, !disabled); onChanged() })}
          >
            {disabled ? 'Switch on' : 'Switch off'}
          </button>
          <button type="button" className="button plain" onClick={onRemove}>Remove</button>
        </span>
      </div>
      <FormError message={error} />
      {data?.length === 0 && <p className="soft">No messages yet.</p>}
      {data && data.length > 0 && (
        <div className="table-scroll">
          <table className="projects">
            <thead><tr><th scope="col">Last messages</th><th scope="col">State</th><th scope="col"><span className="hidden">Send again</span></th></tr></thead>
            <tbody>
              {data.map((d) => {
                const [badge, words] = state(d)
                return (
                  <tr key={d.id}>
                    <td>{EVENTS[d.event] ?? d.event}<br /><span className="soft">{formatChange(d.created_at)}</span></td>
                    <td>
                      <span className={badge}>{words}</span>
                      {d.last_error && <><br /><span className="soft">{d.last_error}</span></>}
                    </td>
                    <td className="right">
                      {!disabled && (d.status !== 'queued' || d.attempts > 0) && (
                        <button type="button" className="button plain" disabled={busy} onClick={() => void run(() => sendAgain(id, d.id))}>
                          Send again
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
