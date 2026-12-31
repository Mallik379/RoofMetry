/** The pages behind the links in emails, and the one that asks for such a link. */
import { useCallback, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { ROLE_NAMES } from '../roles.ts'
import { acceptInvite, askForReset, isTooShort, openInvite, resetPassword, type InviteSeen } from './api.ts'
import { AuthFrame } from './AuthPages.tsx'
import { useAuth } from './AuthProvider.tsx'
import { CodeForm } from './CodeForm.tsx'
import { useSecondStep } from './useSecondStep.ts'

/** The private part of the link stands after `#`, which browsers never send to a server. */
const useToken = () => useLocation().hash.slice(1)

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [answer, setAnswer] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    setAnswer(null)
    try {
      setAnswer((await askForReset(email)).message)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthFrame title="Forgot your password?">
      <p>We send you a link that works once, for 30 minutes.</p>
      <form className="form" onSubmit={(event) => void submit(event)}>
        <Field
          label="Email"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <FormError message={error} />
        {answer && <p role="status" className="advice">{answer}</p>}
        <button type="submit" className="button dark" disabled={busy}>
          Send the link
        </button>
      </form>
      <p>
        <Link to="/sign-in">Back to sign in</Link>
      </p>
    </AuthFrame>
  )
}

export function NewPasswordPage() {
  const token = useToken()
  const navigate = useNavigate()
  const { retry } = useAuth()
  const [password, setPassword] = useState('')
  const [short, setShort] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setError(null)
    setShort(isTooShort(password))
    if (isTooShort(password)) return
    setBusy(true)
    try {
      await resetPassword(token, password)
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
      return
    }
    retry() // whoever was signed in here is signed out by the change
    void navigate('/sign-in', {
      replace: true,
      state: { notice: 'Your password is changed. Sign in with the new one.' },
    })
  }

  return (
    <AuthFrame title="Choose a new password">
      <form className="form" onSubmit={(event) => void submit(event)}>
        <Field
          label="New password"
          type="password"
          autoComplete="new-password"
          required
          hint="At least 12 characters"
          error={short ? 'This password is too short.' : null}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <FormError message={error} />
        <button type="submit" className="button dark" disabled={busy}>
          Save the new password
        </button>
      </form>
      <p>
        <Link to="/forgot-password">Ask for a new link</Link>
      </p>
    </AuthFrame>
  )
}

function Join({ token, invite }: { token: string; invite: InviteSeen }) {
  const navigate = useNavigate()
  const { signedIn } = useAuth()
  const [password, setPassword] = useState('')
  const [short, setShort] = useState(false)
  const customer = invite.role === 'customer'
  const { asked, busy, error, submit, back } = useSecondStep(async (code) => {
    signedIn(await acceptInvite(token, password, code))
    void navigate('/', { replace: true })
  })

  if (asked) {
    return (
      <AuthFrame title="Enter your code">
        <CodeForm button="Join" busy={busy} error={error} onCode={(c) => void submit(c)} onBack={back} />
      </AuthFrame>
    )
  }

  function send(event: FormEvent) {
    event.preventDefault()
    const tooShort = !invite.has_account && isTooShort(password)
    setShort(tooShort)
    if (!tooShort) void submit()
  }

  return (
    <AuthFrame title={customer ? `Your account with ${invite.company}` : `Join ${invite.company}`}>
      <p>
        {customer
          ? 'Here you see your requests and reports.'
          : `You are invited as ${ROLE_NAMES[invite.role].toLowerCase()}.`}{' '}
        {invite.has_account
          ? 'You have an account already. Enter its password to join.'
          : 'Choose a password to start.'}
      </p>
      <form className="form" onSubmit={send}>
        <Field label="Email" type="email" autoComplete="username" readOnly value={invite.email} />
        <Field
          label="Password"
          type="password"
          autoComplete={invite.has_account ? 'current-password' : 'new-password'}
          required
          hint={invite.has_account ? undefined : 'At least 12 characters'}
          error={short ? 'This password is too short.' : null}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <FormError message={error} />
        <button type="submit" className="button dark" disabled={busy}>
          Join
        </button>
      </form>
      {invite.has_account && (
        <p>
          <Link to="/forgot-password">Forgot your password?</Link>
        </p>
      )}
    </AuthFrame>
  )
}

export function InvitePage() {
  const token = useToken()
  const { data, error, reload } = useLoad(
    useCallback((s: AbortSignal) => openInvite(token, s), [token]),
  )
  if (data) return <Join key={token} token={token} invite={data} />
  if (!error) return <p className="loading" role="status">Loading…</p>
  if (error.unreachable) return <ProblemPage error={error} onRetry={reload} />
  return (
    <AuthFrame title="This invite does not work">
      <p role="alert">{error.message}</p>
      <p>
        <Link to="/sign-in">Go to sign in</Link>
      </p>
    </AuthFrame>
  )
}
