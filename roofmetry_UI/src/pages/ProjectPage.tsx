import { useCallback } from 'react'
import { Link, useParams } from 'react-router'
import { getProject, imageUrl } from '../api/projects.ts'
import { useLoad } from '../api/useLoad.ts'
import { ProblemPage } from '../components/ProblemPage.tsx'

/** One project. The viewer and the drawing tools come with UI-3 to UI-8. */
export function ProjectPage() {
  const { id = '' } = useParams()
  const { data, error, reload } = useLoad(useCallback((s: AbortSignal) => getProject(id, s), [id]))
  if (error) return <ProblemPage error={error} onRetry={reload} />
  if (!data) return <p className="loading">Loading…</p>
  return (
    <div className="page">
      <h1>{data.name}</h1>
      {data.image && data.image.page_count > 1 && data.revision === 0 && (
        <Link to={`/projects/${id}/page`}>Choose another page</Link>
      )}
      {data.image && <img className="whole" src={imageUrl(data)} alt="The roof" />}
    </div>
  )
}
