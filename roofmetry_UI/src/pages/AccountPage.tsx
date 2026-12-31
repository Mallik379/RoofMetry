import { PasswordForm } from '../account/PasswordForm.tsx'
import { TwoStep } from '../account/TwoStep.tsx'
import { useLoad } from '../api/useLoad.ts'
import { getAccount } from '../auth/api.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { FormError } from '../components/Field.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { useLeave } from '../shell/useLeave.ts'

export function AccountPage() {
  const { signOut } = useAuth()
  const { leave, problem } = useLeave()
  const { data, error, reload } = useLoad(getAccount)
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  return (
    <div className="page">
      <h1>Your account</h1>
      {!data && <p role="status">Loading…</p>}
      {data && (
        <>
          <p>You are signed in as {data.email}.</p>
          <div className="two-parts">
            <TwoStep account={data} reload={reload} />
            <PasswordForm email={data.email} />
          </div>
          <section aria-labelledby="everywhere" className="under-line">
            <h2 id="everywhere">Where you are signed in</h2>
            <p>Did you leave yourself signed in somewhere? This ends it in every browser, also here.</p>
            <FormError message={problem} />
            <div className="buttons">
              <button type="button" className="button plain" onClick={() => void leave(() => signOut(true))}>
                Sign out everywhere
              </button>
            </div>
          </section>
        </>
      )}
    </div>
  )
}
