import { useState, type ReactNode } from 'react'
import { asApiError } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { Dialog } from '../components/Dialog.tsx'
import { Field, FormError } from '../components/Field.tsx'

/** The question before something that cannot be undone: it names what will be lost, and
 * the server wants the password again. */
export function AskPassword({ title, children, yes, no, danger = true, act, onDone, onNo }: {
  title: string
  children: ReactNode
  yes: string
  no: string
  danger?: boolean
  act: (password: string) => Promise<unknown>
  onDone: () => void
  onNo: () => void
}) {
  const { state } = useAuth()
  const [password, setPassword] = useState('')
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function submit() {
    setChecked(true)
    if (busy || !password) return
    setBusy(true)
    setError(null)
    try {
      await act(password)
    } catch (caught) {
      setError(asApiError(caught).message)
      return setBusy(false)
    }
    onDone()
  }
  return (
    <Dialog title={title} onCancel={busy ? undefined : onNo}>
      {children}
      <form className="form" noValidate onSubmit={(e) => { e.preventDefault(); void submit() }}>
        {/* Tells a password manager whose password this is. */}
        <input type="text" name="username" autoComplete="username" value={state.kind === 'in' ? state.me.user.email : ''} readOnly hidden />
        <Field
          label="Your password" type="password" autoComplete="current-password" firstFocus value={password}
          error={checked && !password ? 'Type your password.' : null} onChange={(e) => setPassword(e.target.value)}
        />
        <FormError message={error} />
        <div className="buttons">
          <button type="submit" className={danger ? 'button danger' : 'button dark'} disabled={busy}>{yes}</button>
          <button type="button" className="button plain" disabled={busy} onClick={onNo}>{no}</button>
        </div>
      </form>
    </Dialog>
  )
}
