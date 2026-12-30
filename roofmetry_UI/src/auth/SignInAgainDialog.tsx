import { ApiError } from '../api/client.ts'
import { Dialog } from '../components/Dialog.tsx'
import { signOut, switchCompany, type Me } from './api.ts'
import { SignInForm } from './SignInForm.tsx'

interface Props {
  before: Me
  onSignedIn: (me: Me) => void
  onLeave: () => void
}

/** The session ended during work. The screen behind stays as it is. */
export function SignInAgainDialog({ before, onSignedIn, onLeave }: Props) {
  async function check(me: Me) {
    let now: Me | null = me
    if (me.company.id !== before.company.id) {
      // Somebody in several companies signs in to the first one; the work here is in another.
      now = await switchCompany(before.company.id).catch((error: unknown) => {
        if (error instanceof ApiError && error.code === 'company_not_found') return null
        throw error
      })
    }
    if (!now) {
      // The open work belongs to the first company and cannot be saved in another one.
      await signOut()
      throw new ApiError(
        409,
        'other_company',
        `This account belongs to another company. Sign in with an account of ` +
          `${before.company.name} to keep your changes.`,
      )
    }
    onSignedIn(now)
  }
  return (
    <Dialog title="Please sign in again">
      <p>
        You were signed out. Your last changes are still here and will be saved once you sign in.
      </p>
      <SignInForm button="Sign in and save" email={before.user.email} onSignedIn={check}>
        <button type="button" className="button plain" onClick={onLeave}>
          Leave without saving
        </button>
      </SignInForm>
    </Dialog>
  )
}
