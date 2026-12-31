import { useCallback, useState, type FormEvent } from 'react'
import { inviteCustomer, listCustomers, shareProject, sharedWith } from '../api/customers.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'

/** Gives one customer a look at the finished reports of this project. */
export function ShareWithCustomer({ project }: { project: string }) {
  const now = useLoad(useCallback((s: AbortSignal) => sharedWith(project, s), [project]))
  const customers = useLoad(listCustomers)
  const [chosen, setChosen] = useState('')
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [said, setSaid] = useState('')

  async function run(work: () => Promise<string>) {
    if (busy) return
    setBusy(true)
    setError(null)
    setSaid('')
    try {
      setSaid(await work())
      now.reload()
      customers.reload()
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }
  const share = (id: string | null, words: string) => run(async () => {
    await shareProject(project, id)
    setChosen('')
    return words
  })

  return (
    <section aria-label="Share with a customer" className="stack">
      <h3>Share with a customer</h3>
      {(now.error ?? customers.error) && !now.data && <p role="alert">This could not be loaded.</p>}
      {now.data?.customer_id ? (
        <>
          <p>{now.data.email} sees this project and its finished reports.</p>
          <button type="button" className="button plain" disabled={busy} onClick={() => void share(null, 'It is not shared any more.')}>
            Stop sharing
          </button>
        </>
      ) : now.data && (
        <>
          <p className="soft">The customer signs in and downloads the finished reports. Nothing else of the project is shown.</p>
          {customers.data && customers.data.length > 0 && (
            <form className="find-line" onSubmit={(e: FormEvent) => {
              e.preventDefault()
              if (chosen) void share(chosen, 'It is shared.')
            }}>
              <div className="field">
                <label htmlFor="customer">Customer</label>
                <select id="customer" required value={chosen} onChange={(e) => setChosen(e.target.value)}>
                  <option value="">Choose…</option>
                  {customers.data.map((c) => <option key={c.id} value={c.id}>{c.email}</option>)}
                </select>
              </div>
              <button type="submit" className="button plain" disabled={busy}>Share</button>
            </form>
          )}
          <form className="find-line" onSubmit={(e: FormEvent) => {
            e.preventDefault()
            void run(async () => {
              await inviteCustomer(email)
              setEmail('')
              return `${email.trim()} gets a link to open an account. Share the project after that.`
            })
          }}>
            <Field label="Somebody without an account" type="email" autoComplete="off" required value={email} onChange={(e) => setEmail(e.target.value)} />
            <button type="submit" className="button plain" disabled={busy}>Invite</button>
          </form>
        </>
      )}
      <FormError message={error} />
      <p role="status">{said}</p>
    </section>
  )
}
