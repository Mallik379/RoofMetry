import { useRef, useState, type FormEvent } from 'react'
import {
  changeRole, getTeam, invite, removeMember, withdrawInvite,
  type Invite, type Member, type TeamRole,
} from '../api/team.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { Dialog } from '../components/Dialog.tsx'
import { Field, FormError } from '../components/Field.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { formatChange } from '../dates.ts'
import { ROLE_NAMES, type Role } from '../roles.ts'
import { ActivityLog } from '../team/ActivityLog.tsx'
import { isLastOwner, rolesToGive } from '../team/owners.ts'

/** A question that is asked before something changes. */
interface Question {
  title: string
  text: string
  button: string
  danger?: boolean
  run: () => Promise<unknown>
  /** It changes what the person asking may do. */
  self?: boolean
  done: string
}

function Ask({ question, onClose }: { question: Question; onClose: (done: boolean) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function go() {
    setBusy(true)
    setError(null)
    try {
      await question.run()
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
      return
    }
    onClose(true)
  }
  return (
    <Dialog title={question.title} onCancel={busy ? undefined : () => onClose(false)}>
      <p>{question.text}</p>
      <FormError message={error} />
      <div className="buttons">
        <button
          type="button"
          className={`button ${question.danger ? 'danger' : 'dark'}`}
          disabled={busy}
          onClick={() => void go()}
        >
          {question.button}
        </button>
        <button
          type="button"
          className="button plain"
          disabled={busy}
          data-first-focus
          onClick={() => onClose(false)}
        >
          Keep as it is
        </button>
      </div>
    </Dialog>
  )
}

function InviteForm({ mine, onSent }: { mine: Role; onSent: (words: string) => void }) {
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<TeamRole>('staff')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const sent = await invite(email, role)
      setEmail('')
      onSent(`The invite for ${sent.email} is on its way. Its link works once, for 7 days.`)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="invite">
      <h2 id="invite">Invite somebody</h2>
      <form className="invite" onSubmit={(event) => void submit(event)}>
        <Field
          label="Email"
          type="email"
          autoComplete="off"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <div className="field">
          <label htmlFor="invite-role">Role</label>
          <select id="invite-role" value={role} onChange={(e) => setRole(e.target.value as TeamRole)}>
            {rolesToGive(mine).map((r) => (
              <option key={r} value={r}>
                {ROLE_NAMES[r]}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" className="button dark" disabled={busy}>
          Send invite
        </button>
      </form>
      <FormError message={error} />
      <p className="soft">
        Staff measure and make reports. Managers also look after the team.
        {mine === 'owner' && ' Owners may do everything.'}
      </p>
    </section>
  )
}

export function TeamPage() {
  const { state, retry } = useAuth()
  const { data, error, reload } = useLoad(getTeam)
  const [question, setQuestion] = useState<Question | null>(null)
  const [said, setSaid] = useState<string | null>(null)
  const [round, setRound] = useState(0)
  const heading = useRef<HTMLHeadingElement>(null)

  if (state.kind !== 'in') return null
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  const me = state.me
  const mine = me.user.role

  function changed(words: string) {
    setSaid(words)
    reload()
    setRound((n) => n + 1)
  }

  function closed(done: boolean) {
    const was = question!
    setQuestion(null)
    if (!done) return
    if (was.self) return retry() // asks the server anew who I am and what I may do
    changed(was.done)
    heading.current?.focus() // the button that opened the question may be gone
  }

  const askRole = (m: Member, role: TeamRole) => {
    const self = m.user_id === me.user.id
    const name = ROLE_NAMES[role].toLowerCase()
    setQuestion({
      title: self ? `Change your own role to ${name}?` : `Make ${m.email} ${role === 'owner' ? 'an' : 'a'} ${role === 'staff' ? 'staff member' : name}?`,
      text: self
        ? 'You lose what only an owner or a manager may do. Another owner can change it back.'
        : `Now: ${ROLE_NAMES[m.role].toLowerCase()}. The change counts at once.`,
      button: 'Change the role',
      run: () => changeRole(m.user_id, role),
      self,
      done: `${m.email}: the role is now ${name}.`,
    })
  }

  const askRemove = (m: Member) => {
    const self = m.user_id === me.user.id
    setQuestion({
      title: self ? `Leave ${me.company.name}?` : `Remove ${m.email}?`,
      text: self
        ? `You (${m.email}) lose access to its projects at once. Somebody else has to invite you again.`
        : `${m.email} loses access to ${me.company.name} at once. The projects stay.`,
      button: self ? 'Leave the company' : 'Remove',
      danger: true,
      run: () => removeMember(m.user_id),
      self,
      done: `${m.email} was removed from the team.`,
    })
  }

  const askCancel = (i: Invite) =>
    setQuestion({
      title: `Cancel the invite for ${i.email}?`,
      text: 'The link in the email stops working.',
      button: 'Cancel the invite',
      danger: true,
      run: () => withdrawInvite(i.id),
      done: `The invite for ${i.email} was cancelled.`,
    })

  const mayTouch = (role: TeamRole) => mine === 'owner' || role !== 'owner'

  return (
    <div className="page">
      <h1 ref={heading} tabIndex={-1}>
        Team
      </h1>
      {/* Always there, so that a screen reader hears what is written into it. */}
      <p role="status" className={said ? 'advice' : 'hidden'}>
        {data ? said : 'Loading…'}
      </p>
      {error && <FormError message={error.message} />}
      {data && (
        <>
          <div className="table-scroll">
            <table className="projects">
              <thead>
                <tr>
                  <th scope="col">Person</th>
                  <th scope="col">Role</th>
                  <th scope="col">Last sign-in</th>
                  <th scope="col">
                    <span className="hidden">Remove</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.members.map((m) => {
                  const last = isLastOwner(m, data.members)
                  const self = m.user_id === me.user.id
                  const open = mayTouch(m.role) && !last
                  return (
                    <tr key={m.user_id}>
                      <th scope="row">
                        {m.email}
                        {self && ', you'}
                        {m.disabled && <span className="badge">Switched off</span>}
                      </th>
                      <td>
                        {open ? (
                          <select
                            aria-label={`Role of ${m.email}`}
                            value={m.role}
                            onChange={(e) => askRole(m, e.target.value as TeamRole)}
                          >
                            {rolesToGive(mine).map((r) => (
                              <option key={r} value={r}>
                                {ROLE_NAMES[r]}
                              </option>
                            ))}
                          </select>
                        ) : (
                          ROLE_NAMES[m.role]
                        )}
                      </td>
                      <td className="when">{m.last_sign_in ? formatChange(m.last_sign_in) : 'Not yet'}</td>
                      <td className="right">
                        {open ? (
                          <button type="button" className="button plain" onClick={() => askRemove(m)}>
                            {self ? 'Leave' : 'Remove'}
                            {!self && <span className="hidden"> {m.email}</span>}
                          </button>
                        ) : (
                          <span className="soft why">
                            {last
                              ? 'The last owner cannot be removed. Make somebody else an owner first.'
                              : 'Only an owner can change or remove an owner.'}
                          </span>
                        )}
                      </td>
                    </tr>
                  )
                })}
                {data.invites.map((i) => (
                  <tr key={i.id}>
                    <th scope="row">
                      {i.email}
                      <p className="soft">Invited, ends {formatChange(i.expires_at)}</p>
                    </th>
                    <td>{ROLE_NAMES[i.role]}</td>
                    <td>
                      <span className="badge">Not joined yet</span>
                    </td>
                    <td className="right">
                      {mayTouch(i.role) && (
                        <button type="button" className="button plain" onClick={() => askCancel(i)}>
                          Cancel<span className="hidden"> the invite for {i.email}</span>
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="two-parts">
            <InviteForm mine={mine} onSent={changed} />
            {mine === 'owner' && <ActivityLog people={data.members.map((m) => m.email)} round={round} />}
          </div>
        </>
      )}
      {question && <Ask question={question} onClose={closed} />}
    </div>
  )
}
