import { useEffect, useState } from 'react'
import { runCheck, type Check, type CheckState, type Source } from '../api/platform.ts'
import { asApiError } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { formatChange } from '../dates.ts'
import { checkName, every, sourceName, stillWaiting } from './words.ts'

const STATES: Record<CheckState | 'not_checked', [string, string]> = {
  ok: ['badge confirmed', 'Working'],
  problem: ['badge red', 'Problem'],
  failed: ['badge red', 'The check failed'],
  not_checked: ['badge', 'Not checked yet'],
}
const State = ({ state }: { state: keyof typeof STATES }) => <span className={STATES[state][0]}>{STATES[state][1]}</span>

export function Sources({ sources }: { sources: Source[] }) {
  return (
    <section className="under-line" aria-labelledby="sources">
      <h2 id="sources">Photo and height sources</h2>
      <div className="table-scroll">
        <table className="projects">
          <thead>
            <tr><th scope="col">Source</th><th scope="col">Gives</th><th scope="col">State</th><th scope="col" className="right">Last check</th></tr>
          </thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s.offers + s.name}>
                <td><span className="strong">{sourceName(s.name)}</span><br /><span className="soft">{s.area}</span></td>
                <td>{{ photos: 'Photos', heights: 'Heights', addresses: 'Addresses' }[s.offers]}</td>
                <td><State state={s.state} />{s.state !== 'ok' && s.says && <><br /><span className="soft">{s.says}</span></>}</td>
                <td className="right">{s.checked_at ? formatChange(s.checked_at) : 'Never'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

const ASK_AGAIN_MS = 2000
const PATIENCE_MS = 120_000

/** "Run now" asks the worker, which needs a moment. Until the new result is there, the row
 * says so and shows no old result as if it were new. */
export function Checks({ checks: planned, reload }: { checks: Check[]; reload: () => void }) {
  // Cleaning up is planned like a check, but it looks at nothing and has no result.
  const checks = planned.filter((c) => c.name !== 'cleaning')
  const [asked, setAsked] = useState<Record<string, string | null>>({})
  const [since, setSince] = useState(0)
  const [late, setLate] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const waiting = stillWaiting(asked, checks)
  const any = waiting.length > 0

  useEffect(() => {
    if (!any) return
    const timer = setInterval(() => {
      if (Date.now() - since < PATIENCE_MS) return reload()
      setAsked({})
      setLate(true)
    }, ASK_AGAIN_MS)
    return () => clearInterval(timer)
  }, [any, since, reload])

  async function run(which: Check[]) {
    setError(null)
    setLate(false)
    try {
      await Promise.all(which.map((c) => runCheck(c.name)))
      setAsked((before) => ({ ...before, ...Object.fromEntries(which.map((c) => [c.name, c.last?.at ?? null])) }))
      setSince(Date.now())
    } catch (caught) {
      setError(asApiError(caught).message)
    }
  }

  return (
    <section className="under-line" aria-labelledby="checks">
      <div className="page-head">
        <h2 id="checks">Checks</h2>
        {checks.length > 0 && (
          <button type="button" className="button plain" disabled={any} onClick={() => void run(checks)}>
            Run all checks
          </button>
        )}
      </div>
      <FormError message={error} />
      {late && <p role="alert">The worker did not do it in two minutes. Is it running?</p>}
      {checks.length === 0 && <p className="soft">No check is planned yet. The worker plans them when it starts.</p>}
      {checks.length > 0 && (
        <div className="table-scroll">
          <table className="projects">
            <thead>
              <tr>
                <th scope="col">Check</th><th scope="col">State</th><th scope="col">Last check</th>
                <th scope="col"><span className="hidden">Run</span></th>
              </tr>
            </thead>
            <tbody>
              {checks.map((c) => {
                const busy = waiting.includes(c.name)
                return (
                  <tr key={c.name}>
                    <td><span className="strong">{checkName(c.name)}</span><br /><span className="soft">{every(c.every_minutes)}</span></td>
                    <td>
                      {busy ? <span role="status">Waiting for the worker…</span> : (
                        <>
                          <State state={c.last?.state ?? 'not_checked'} />
                          {c.last?.says && <><br /><span className="soft">{c.last.says}</span></>}
                        </>
                      )}
                    </td>
                    <td>{busy ? '' : c.last ? formatChange(c.last.at) : 'Never'}</td>
                    <td className="right">
                      <button type="button" className="button plain" disabled={busy} onClick={() => void run([c])}>
                        Run now<span className="hidden">: {checkName(c.name)}</span>
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
