import { useState, type FormEvent, type ReactNode } from 'react'
import { Field, FormError } from '../components/Field.tsx'
import { PRODUCT_NAME } from '../product.ts'

interface Props {
  button: string
  busy: boolean
  error: string | null
  onCode: (code: string) => void
  onBack: () => void
  children?: ReactNode
}

/** The second step of signing in: six digits from the app, or a recovery code. */
export function CodeForm({ button, busy, error, onCode, onBack, children }: Props) {
  const [recovery, setRecovery] = useState(false)
  const [code, setCode] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!busy) onCode(code)
  }

  return (
    <form className="form" onSubmit={submit}>
      <p>
        {recovery
          ? 'Type one of the recovery codes you saved. Each works once.'
          : `Open your authenticator app and type the six digits for ${PRODUCT_NAME}.`}
      </p>
      <Field
        key={String(recovery)} // the other kind of code starts empty and gets the focus
        label={recovery ? 'Recovery code' : 'Six-digit code'}
        className="code"
        autoFocus
        required
        autoComplete={recovery ? 'off' : 'one-time-code'}
        inputMode={recovery ? 'text' : 'numeric'}
        maxLength={40}
        spellCheck={false}
        value={code}
        onChange={(e) => setCode(e.target.value)}
      />
      <FormError message={error} />
      <div className="buttons">
        <button type="submit" className="button dark" disabled={busy}>
          {button}
        </button>
        {children}
      </div>
      <p>
        {recovery ? 'Phone at hand again? ' : 'No phone at hand? '}
        <button
          type="button"
          className="link"
          onClick={() => {
            setRecovery(!recovery)
            setCode('')
          }}
        >
          {recovery ? 'Use the app' : 'Use a recovery code'}
        </button>
      </p>
      <p>
        <button type="button" className="link" onClick={onBack}>
          Back
        </button>
      </p>
    </form>
  )
}
