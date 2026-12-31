import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Field, FormError } from '../components/Field.tsx'
import { signIn, type Me } from './api.ts'
import { CodeForm } from './CodeForm.tsx'
import { useSecondStep } from './useSecondStep.ts'

interface Props {
  button: string
  email?: string
  /** May refuse the account by throwing. */
  onSignedIn: (me: Me) => void | Promise<void>
  /** The form asks for the code now, or for the password again. */
  onSecondStep?: (asked: boolean) => void
  children?: ReactNode
}

export function SignInForm({ button, email: first = '', onSignedIn, onSecondStep, children }: Props) {
  const [email, setEmail] = useState(first)
  const [password, setPassword] = useState('')
  const { asked, busy, error, submit, back } = useSecondStep(async (code) =>
    onSignedIn(await signIn(email, password, code)),
  )
  useEffect(() => onSecondStep?.(asked), [asked, onSecondStep])

  if (asked) {
    return (
      <CodeForm button={button} busy={busy} error={error} onCode={(c) => void submit(c)} onBack={back}>
        {children}
      </CodeForm>
    )
  }

  function send(event: FormEvent) {
    event.preventDefault()
    void submit()
  }

  return (
    <form className="form" onSubmit={send}>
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
