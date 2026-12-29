import { request } from '../api/client.ts'
import { useLoad } from '../api/useLoad.ts'
import { ProblemPage } from '../components/ProblemPage.tsx'

const getProjects = (signal: AbortSignal) => request<unknown[]>('/api/projects', { signal })

/** The list itself comes with UI-2. */
export function ProjectsPage() {
  const { data, error, reload } = useLoad(getProjects)
  if (error) return <ProblemPage error={error} onRetry={reload} />
  return (
    <div className="page">
      <h1>Projects</h1>
      {data ? <p>There are no projects yet.</p> : <p role="status">Loading…</p>}
    </div>
  )
}
