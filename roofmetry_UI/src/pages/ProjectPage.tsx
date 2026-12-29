import { useCallback } from 'react'
import { useParams } from 'react-router'
import { getProject } from '../api/projects.ts'
import { useLoad } from '../api/useLoad.ts'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { Editor } from '../editor/Editor.tsx'

export function ProjectPage() {
  const { id = '' } = useParams()
  const { data, error, reload } = useLoad(useCallback((s: AbortSignal) => getProject(id, s), [id]))
  if (error) return <ProblemPage error={error} onRetry={reload} />
  if (!data || data.id !== id) return <p className="loading">Loading…</p>
  if (!data.image) {
    return (
      <div className="page">
        <h1>{data.name}</h1>
        <p>This project has no photo yet.</p>
      </div>
    )
  }
  return <Editor key={`${data.id} ${data.image.page}`} project={data} image={data.image} />
}
