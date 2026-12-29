import { useState, type FormEvent, type ReactNode } from 'react'
import { asApiError } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'
import { signIn, type Me } from './api.ts'

interface Props {
  button: string
  email?: string
  /** May refuse the account by throwing. */
  onSignedIn: (me: Me) => void | Promise<void>
  children?: ReactNode
}

export function SignInForm({ button, email: first = '', onSignedIn, children }: Props) {
  const [email, setEmail] = useState(first)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await onSignedIn(await signIn(email, password))
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  return (
    <form className="form" onSubmit={(event) => void submit(event)}>
      <Field
        label="Email"
        type="email"
        autoComplete="username"
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
      />
      <Field
        label="Password"
        type="password"
        autoComplete="current-password"
        required
        firstFocus={first !== ''}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <FormError message={error} />
      <div className="buttons">
        <button type="submit" className="button dark" disabled={busy}>
          {button}
        </button>
        {children}
      </div>
    </form>
  )
}
