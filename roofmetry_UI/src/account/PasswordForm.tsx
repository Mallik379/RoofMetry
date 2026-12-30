import { useState, type FormEvent } from 'react'
import { asApiError } from '../api/useLoad.ts'
import { changePassword, isTooShort } from '../auth/api.ts'
import { Field, FormError } from '../components/Field.tsx'

export function PasswordForm({ email }: { email: string }) {
  const [before, setBefore] = useState('')
  const [after, setAfter] = useState('')
  const [short, setShort] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setError(null)
    setDone(false)
    setShort(isTooShort(after))
    if (isTooShort(after)) return
    setBusy(true)
    try {
      await changePassword(before, after)
      setBefore('')
      setAfter('')
      setDone(true)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="password">
      <h2 id="password">Password</h2>
      <form className="form" onSubmit={(event) => void submit(event)}>
        {/* Tells a password manager whose password this is. */}
        <input type="email" autoComplete="username" value={email} readOnly hidden />
        <Field
          label="Current password"
          type="password"
          autoComplete="current-password"
          required
          value={before}
          onChange={(e) => setBefore(e.target.value)}
        />
        <Field
          label="New password"
          type="password"
          autoComplete="new-password"
          required
          hint="At least 12 characters"
          error={short ? 'This password is too short.' : null}
          value={after}
          onChange={(e) => setAfter(e.target.value)}
        />
        <FormError message={error} />
        <div className="buttons">
          <button type="submit" className="button plain" disabled={busy}>
            Change password
          </button>
        </div>
        <p role="status">{done && 'Your password is changed. Your other browsers were signed out.'}</p>
      </form>
    </section>
  )
}
