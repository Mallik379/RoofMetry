import { useMemo, useState, type FormEvent } from 'react'
import { getUsage, listKeys, makeKey, RIGHTS, stopKey, type Key, type Right } from '../api/keys.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Ask } from '../components/Ask.tsx'
import { CopyButton } from '../components/CopyButton.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { ShownOnce } from '../components/ShownOnce.tsx'
import { formatChange } from '../dates.ts'
import { UsageChart } from '../software/UsageChart.tsx'
import { everyDay } from '../software/usage.ts'
import { Webhooks } from '../software/Webhooks.tsx'

const EXAMPLE = `curl -X POST \\
  ${location.origin}/api/v1/projects/from-address \\
  -H "Authorization: Bearer $KEY" \\
  -H "Idempotency-Key: order-1001" \\
  -H "Content-Type: application/json" \\
  -d '{"name": "Order 1001", "display_units": "ft",
       "label": "12 Sample St, Lexington, KY",
       "match": "exact", "lon": -84.5, "lat": 38.05,
       "building_id": null, "x": 600, "y": 600}'`

/** Keys and webhooks, for owners. A secret is shown once, and only one at a time. */
export function SoftwarePage() {
  const keys = useLoad(listKeys)
  const usage = useLoad(getUsage)
  const days = useMemo(() => usage.data && everyDay(usage.data), [usage.data])
  const [secret, setSecret] = useState<{ kind: 'key' | 'webhook'; text: string } | null>(null)
  const [stopping, setStopping] = useState<Key | null>(null)
  if (keys.error && !keys.data) return <ProblemPage error={keys.error} onRetry={keys.reload} />
  const month = days?.reduce((sum, d) => sum + d.calls, 0) ?? 0
  return (
    <div className="page">
      <h1>API</h1>
      <div className="website-page">
        <div className="stack">
          {secret && (
            <ShownOnce
              key={secret.text} secret={secret.text} onDone={() => setSecret(null)}
              title={secret.kind === 'key' ? 'Your new key' : 'The secret of your new address'}
            >
              <p>
                {secret.kind === 'key'
                  ? 'Whoever has this key can work in the name of your company. It belongs on your server, never into a web page.'
                  : 'With it your software checks that a message really comes from here.'}
              </p>
            </ShownOnce>
          )}
          <section aria-labelledby="keys">
            <h2 id="keys">Keys</h2>
            {keys.data?.length === 0 && <p className="soft">There is no key yet. A key lets your own software order and read measurements.</p>}
            {keys.data && keys.data.length > 0 && (
              <div className="table-scroll">
                <table className="projects">
                  <thead>
                    <tr>
                      <th scope="col">Key</th><th scope="col">May</th><th scope="col">Last used</th>
                      <th scope="col"><span className="hidden">Stop</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {keys.data.map((k) => (
                      <tr key={k.id}>
                        <td><span className="strong">{k.name}</span><br /><span className="soft">{k.starts_with}…</span></td>
                        <td>{k.scopes.map((s) => RIGHTS[s] ?? s).join(', ')}</td>
                        <td>{k.last_used_at ? formatChange(k.last_used_at) : 'Never'}</td>
                        <td className="right">
                          {k.works
                            ? <button type="button" className="button plain" onClick={() => setStopping(k)}>Stop<span className="hidden"> {k.name}</span></button>
                            : <span className="badge">Stopped</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {!secret && <NewKey onMade={(text) => { setSecret({ kind: 'key', text }); keys.reload() }} />}
          </section>
          <Webhooks closed={secret !== null} onSecret={(text) => setSecret({ kind: 'webhook', text })} />
        </div>
        <div className="stack">
          <section aria-labelledby="order">
            <h2 id="order">Order a measurement</h2>
            <pre className="code">{EXAMPLE}</pre>
            <p className="soft">The key stays on your server. Sending the same order twice creates one project.</p>
            <div className="buttons">
              <a className="button plain" href="/api/v1/docs" target="_blank" rel="noopener">Open the documentation</a>
              <CopyButton text={EXAMPLE} what="the example">Copy</CopyButton>
            </div>
          </section>
          <section aria-labelledby="usage">
            <h2 id="usage">Calls</h2>
            {usage.error && !days && <p role="alert">The calls could not be loaded.</p>}
            {days && (
              <>
                <dl className="facts">
                  <div><dt>Today</dt><dd>{days.at(-1)!.calls.toLocaleString('en-US')}</dd></div>
                  <div><dt>Last 30 days</dt><dd>{month.toLocaleString('en-US')}</dd></div>
                </dl>
                <UsageChart days={days} />
              </>
            )}
          </section>
        </div>
      </div>
      {stopping && (
        <Ask
          title={`Stop the key ${stopping.name}?`}
          words="Software that uses it is refused at once. A stopped key cannot be started again."
          yes="Stop the key" danger act={() => stopKey(stopping.id)}
          onNo={() => setStopping(null)} onDone={() => { setStopping(null); keys.reload() }}
        />
      )}
    </div>
  )
}

function NewKey({ onMade }: { onMade: (key: string) => void }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [rights, setRights] = useState<Right[]>(['projects:read'])
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setChecked(true)
    if (busy || !name.trim() || rights.length === 0) return
    setBusy(true)
    setError(null)
    try {
      onMade((await makeKey(name, rights)).key)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  if (!open) return <button type="button" className="button dark" onClick={() => setOpen(true)}>Create a key</button>
  return (
    <form className="form grey-box" noValidate onSubmit={(e) => void submit(e)}>
      <Field
        label="Name" autoFocus maxLength={80} autoComplete="off" value={name} hint="What uses it, for example “Office software”"
        error={checked && !name.trim() ? 'Give the key a name.' : null} onChange={(e) => setName(e.target.value)}
      />
      <fieldset className="in-report">
        <legend>It may</legend>
        {(Object.keys(RIGHTS) as Right[]).map((r) => (
          <label key={r}>
            <input type="checkbox" checked={rights.includes(r)} onChange={(e) => setRights(e.target.checked ? [...rights, r] : rights.filter((x) => x !== r))} />
            {RIGHTS[r]}
          </label>
        ))}
        {checked && rights.length === 0 && <p className="field-error">Choose at least one.</p>}
      </fieldset>
      <FormError message={error} />
      <div className="buttons">
        <button type="submit" className="button dark" disabled={busy}>Create the key</button>
        <button type="button" className="button plain" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </form>
  )
}
