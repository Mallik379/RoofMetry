import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { getJob } from '../api/jobs.ts'
import type { JobOf } from '../api/projects.ts'
import { asApiError } from '../api/useLoad.ts'
import { nextBuilding } from './jobs.ts'

/** On a building of a job: which one it is, and on to the next without the list. */
export function NextBuilding({ project, job, leave }: {
  project: string
  job: JobOf
  /** Saves what is open. False when it could not be saved: then the page stays. */
  leave?: () => Promise<boolean>
}) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const list = `/projects/jobs/${job.id}`

  async function next() {
    setBusy(true)
    setError(null)
    try {
      if (leave && !(await leave())) return setError('The last change is not saved yet. Try again in a moment.')
      const to = nextBuilding(await getJob(job.id), project)
      // Nothing left to work on: the list shows that, and has the combined report.
      void navigate(to ? `/projects/${to.project_id}` : list)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="of-job">
      <p>
        {job.label} of <Link to={list}>{job.name}</Link>
      </p>
      <button type="button" className="button plain" disabled={busy} onClick={() => void next()}>
        Next building
      </button>
      {error && <p className="field-error" role="alert">{error}</p>}
    </div>
  )
}
