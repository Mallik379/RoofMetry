import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, Navigate, Outlet, useLocation } from 'react-router'
import { asApiError } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'
import { RoofSign } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { RoofPicture } from '../components/RoofPicture.tsx'
import { PRODUCT_NAME } from '../product.ts'
import { isTooShort, signUp } from './api.ts'
import { useAuth } from './AuthProvider.tsx'
import { SignInForm } from './SignInForm.tsx'
import { homeOf, type Role } from '../roles.ts'

function Loading() {
  return (
    <p className="loading" role="status">
      Loading…
    </p>
  )
}

/** Everything inside needs a signed-in person. Others go to the sign-in page and come back. */
export function SignedInOnly() {
  const { state, retry } = useAuth()
  const location = useLocation()
  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'problem') return <ProblemPage error={state.error} onRetry={retry} />
  if (state.kind === 'out') return <Navigate to="/sign-in" replace state={{ from: location }} />
  return <Outlet />
}

/** Pages for some roles only. Others go to their own first page instead of a refusal. */
export function RolesOnly({ roles }: { roles: readonly Role[] }) {
  const { state } = useAuth()
  if (state.kind !== 'in') return null
  const { role } = state.me.user
  return roles.includes(role) ? <Outlet /> : <Navigate to={homeOf(role)} replace />
}

/** The people who run the whole app, whatever their role in a company is. */
export function PlatformStaffOnly() {
  const { state } = useAuth()
  if (state.kind !== 'in') return null
  const { role, platform_staff } = state.me.user
  return platform_staff ? <Outlet /> : <Navigate to={homeOf(role)} replace />
}

/** The page of somebody who is not signed in yet. Who is signed in goes on to the app. */
function AuthPage({ title, children }: { title: string; children: ReactNode }) {
  const { state, retry } = useAuth()
  const location = useLocation()
  if (state.kind === 'loading') return <Loading />
  if (state.kind === 'problem') return <ProblemPage error={state.error} onRetry={retry} />
  if (state.kind === 'in') {
    const from = (location.state as { from?: { pathname: string; search: string } } | null)?.from
    return <Navigate to={from ? from.pathname + from.search : '/'} replace />
  }
  return <AuthFrame title={title}>{children}</AuthFrame>
}

export function AuthFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="auth">
      <main className="auth-side">
        <div className="auth-brand">
          <span className="sign">
            <RoofSign />
          </span>
          {PRODUCT_NAME}
        </div>
        <div className="auth-form">
          <h1>{title}</h1>
          {children}
        </div>
      </main>
      <RoofPicture />
    </div>
  )
}

export function SignInPage() {
  const { signedIn } = useAuth()
  const { state } = useLocation()
  const [second, setSecond] = useState(false)
  const notice = (state as { notice?: string } | null)?.notice
  return (
    <AuthPage title={second ? 'Enter your code' : 'Sign in'}>
      {notice && !second && <p role="status">{notice}</p>}
      <SignInForm button="Sign in" onSignedIn={signedIn} onSecondStep={setSecond} />
      {!second && (
        <>
          <p>
            <Link to="/forgot-password">Forgot your password?</Link>
          </p>
          <p>
            New here?{' '}
            <Link to="/sign-up" state={state}>
              Create an account
            </Link>
          </p>
        </>
      )}
    </AuthPage>
  )
}

export function SignUpPage() {
  const { signedIn } = useAuth()
  const { state } = useLocation()
  const [company, setCompany] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [short, setShort] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setError(null)
    const tooShort = isTooShort(password)
    setShort(tooShort)
    if (tooShort) return
    setBusy(true)
    try {
      signedIn(await signUp(company, email, password))
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  return (
    <AuthPage title="Create your account">
      <form className="form" onSubmit={(event) => void submit(event)}>
        <Field
          label="Company name"
          autoComplete="organization"
          required
          maxLength={120}
          value={company}
          onChange={(e) => setCompany(e.target.value)}
        />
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
          autoComplete="new-password"
          required
          hint="At least 12 characters"
          error={short ? 'This password is too short.' : null}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <FormError message={error} />
        <button type="submit" className="button dark" disabled={busy}>
          Create account
        </button>
      </form>
      <p>
        Already have an account?{' '}
        <Link to="/sign-in" state={state}>
          Sign in
        </Link>
      </p>
    </AuthPage>
  )
}
