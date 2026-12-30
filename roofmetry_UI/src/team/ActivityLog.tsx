import { useCallback, useEffect, useRef, useState } from 'react'
import { getActivity, type Activity } from '../api/team.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { formatChange } from '../dates.ts'
import { ACTIVITY_KINDS, activityWords } from './activity.ts'

interface Props {
  people: string[]
  /** Changes when something was done on this page, so that the log shows it. */
  round: number
}

/** What happened in the company, for its owner. */
export function ActivityLog({ people, round }: Props) {
  const [action, setAction] = useState('')
  const [actor, setActor] = useState('')
  const { data, error, reload } = useLoad(
    useCallback((s: AbortSignal) => getActivity({ action, actor }, s), [action, actor]),
  )
  const [older, setOlder] = useState<{ entries: Activity[]; next: number | null } | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const latest = useRef(data)
  useEffect(() => {
    latest.current = data
    setOlder(null)
  }, [data])
  useEffect(() => {
    if (round > 0) reload()
  }, [round, reload])

  const entries = [...(data?.entries ?? []), ...(older?.entries ?? [])]
  const next = older ? older.next : (data?.next_before ?? null)

  async function more() {
    if (next === null) return
    const first = data
    setBusy(true)
    setProblem(null)
    try {
      const page = await getActivity({ action, actor, before: next })
      // Another filter may have been chosen meanwhile.
      if (first === latest.current) {
        setOlder({ entries: [...(older?.entries ?? []), ...page.entries], next: page.next_before })
      }
    } catch (caught) {
      setProblem(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="activity" className="activity">
      <h2 id="activity">Latest activity</h2>
      <div className="list-tools">
        <label>
          Show{' '}
          <select value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">Everything</option>
            {ACTIVITY_KINDS.map((k) => (
              <option key={k.action} value={k.action}>
                {k.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          by{' '}
          <select value={actor} onChange={(e) => setActor(e.target.value)}>
            <option value="">everybody</option>
            {people.map((email) => (
              <option key={email}>{email}</option>
            ))}
          </select>
        </label>
      </div>
      {data && entries.length === 0 && <p role="status">Nothing like this happened yet.</p>}
      <ul className="versions">
        {entries.map((e) => (
          <li key={e.id}>
            <span>
              <span className="strong">{e.actor}</span> {activityWords(e)}
            </span>
            <span className="soft when">{formatChange(e.created_at)}</span>
          </li>
        ))}
      </ul>
      {(problem ?? error) && (
        <p className="form-error" role="alert">
          {problem ?? error?.message}
        </p>
      )}
      {next !== null && (
        <button type="button" className="button plain" disabled={busy} onClick={() => void more()}>
          Show older
        </button>
      )}
    </section>
  )
}
