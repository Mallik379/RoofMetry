import { useEffect } from 'react'
import { getHealth } from '../api/client.ts'
import { useLoad } from '../api/useLoad.ts'

const EVERY_MS = 5000

/** Says whether the backend and its database can be reached, and keeps looking. */
export function StatusPage() {
  const { data, error, loading, reload } = useLoad(getHealth)
  useEffect(() => {
    if (loading) return
    const timer = setTimeout(reload, EVERY_MS)
    return () => clearTimeout(timer)
  }, [loading, reload])

  let line = 'Checking…'
  if (error) line = error.message
  else if (data) line = 'The server and its database are working.'
  return (
    <div className="page">
      <h1>Server status</h1>
      <p role="status" className={error ? 'state bad' : 'state'}>
        {line}
      </p>
      <button type="button" className="button dark" onClick={reload}>
        Check now
      </button>
    </div>
  )
}
