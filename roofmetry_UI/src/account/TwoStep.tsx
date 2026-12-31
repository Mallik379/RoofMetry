import { useEffect, useState, type FormEvent } from 'react'
import { ApiError } from '../api/client.ts'
import { asApiError } from '../api/useLoad.ts'
import {
  newRecoveryCodes, startTwoStep, turnTwoStepOff, turnTwoStepOn, type Account,
} from '../auth/api.ts'
import { Field, FormError } from '../components/Field.tsx'
import { QrCode } from './QrCode.tsx'
import { RecoveryCodes } from './RecoveryCodes.tsx'

type Doing = 'nothing' | 'setting-up' | 'new-codes' | 'switching-off'

/** Two-step sign-in: off, being set up, or on. */
export function TwoStep({ account, reload }: { account: Account; reload: () => void }) {
  const [doing, setDoing] = useState<Doing>('nothing')
  const [secret, setSecret] = useState<{ secret: string; link: string } | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [said, setSaid] = useState<string | null>(null)

  useEffect(() => {
    if (!codes) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [codes])

  function begin(what: Doing) {
    setDoing(what)
    setSecret(null)
    setPassword('')
    setCode('')
    setError(null)
    setSaid(null)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      if (doing === 'setting-up' && !secret) {
        setSecret(await startTwoStep(password))
        setPassword('')
      } else if (doing === 'switching-off') {
        await turnTwoStepOff(password, code)
        begin('nothing')
        setSaid('Two-step sign-in is off.')
        reload()
      } else {
        const made = await (doing === 'new-codes' ? newRecoveryCodes(password, code) : turnTwoStepOn(code))
        begin('nothing')
        setCodes(made.recovery_codes)
        reload()
      }
    } catch (caught) {
      setError(asApiError(caught).message)
      setCode('')
      // Done or begun anew in another tab: show how it really stands.
      if (caught instanceof ApiError && ['already_on', 'not_on', 'not_started'].includes(caught.code)) {
        setDoing('nothing')
        setSecret(null)
        reload()
      }
    } finally {
      setBusy(false)
    }
  }

  const passwordField = (
    <Field
      label="Your password"
      type="password"
      autoComplete="current-password"
      autoFocus
      required
      value={password}
      onChange={(e) => setPassword(e.target.value)}
    />
  )
  const cancel = (
    <button type="button" className="button plain" disabled={busy} onClick={() => begin('nothing')}>
      Cancel
    </button>
  )

  return (
    <section aria-labelledby="two-step">
      <h2 id="two-step">Two-step sign-in</h2>
      <p className="soft">Protects your account if somebody learns your password.</p>
      <p role="status">{said}</p>
      {codes ? (
        <RecoveryCodes codes={codes} email={account.email} onDone={() => setCodes(null)} />
      ) : (
        account.two_step && (
          <p className="advice">
            <span className="strong">It is on.</span>{' '}
            {account.recovery_codes_left === 0
              ? 'No recovery codes are left. Make new ones.'
              : `${account.recovery_codes_left} recovery code${account.recovery_codes_left === 1 ? '' : 's'} left.`}
          </p>
        )
      )}
      {doing === 'nothing' && <FormError message={error} />}
      {doing === 'nothing' && !codes && (
        <div className="buttons">
          {account.two_step ? (
            <>
              <button type="button" className="button plain" onClick={() => begin('new-codes')}>
                New recovery codes
              </button>
              <button type="button" className="button plain" onClick={() => begin('switching-off')}>
                Switch it off
              </button>
            </>
          ) : (
            <button type="button" className="button dark" onClick={() => begin('setting-up')}>
              Set it up
            </button>
          )}
        </div>
      )}
      {doing !== 'nothing' && (
        <form className="form two-step" onSubmit={(event) => void submit(event)}>
          {secret ? (
            <>
              <QrCode text={secret.link} label="QR code for your authenticator app" />
              <div className="form">
                <p>1. Scan this with your authenticator app.</p>
                <p className="soft">
                  No camera? Type this key into the app: <code>{secret.secret.match(/.{1,4}/g)?.join(' ')}</code>
                </p>
                <Field
                  label="2. Type the code it shows"
                  className="code"
                  autoFocus
                  required
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={40}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                />
                <FormError message={error} />
                <div className="buttons">
                  <button type="submit" className="button dark" disabled={busy}>
                    Turn it on
                  </button>
                  {cancel}
                </div>
                <p className="soft">You then get 10 recovery codes for a lost phone.</p>
              </div>
            </>
          ) : (
            <div className="form">
              {doing === 'switching-off' && (
                <p>Afterwards your password alone is enough to sign in. The recovery codes stop working.</p>
              )}
              {doing === 'new-codes' && <p>The codes you have now stop working.</p>}
              {passwordField}
              {doing !== 'setting-up' && (
                <Field
                  label="Code from the app, or a recovery code"
                  autoComplete="one-time-code"
                  required
                  maxLength={40}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                />
              )}
              <FormError message={error} />
              <div className="buttons">
                <button
                  type="submit"
                  className={`button ${doing === 'switching-off' ? 'danger' : 'dark'}`}
                  disabled={busy}
                >
                  {doing === 'setting-up' ? 'Go on' : doing === 'new-codes' ? 'Make new codes' : 'Switch it off'}
                </button>
                {cancel}
              </div>
            </div>
          )}
        </form>
      )}
    </section>
  )
}
