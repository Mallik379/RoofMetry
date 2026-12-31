import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'
import { getProject, type ProjectDetail } from '../api/projects.ts'
import { useLoad } from '../api/useLoad.ts'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { Editor } from '../editor/Editor.tsx'
import { NextBuilding } from '../jobs/NextBuilding.tsx'
import { Preparing } from '../projects/Preparing.tsx'
import { uploadFor } from '../projects/start.ts'

const ASK_EVERY_MS = 2000

function WithoutPhoto({ project }: { project: ProjectDetail }) {
  return (
    <div className="page">
      <h1>{project.name}</h1>
      {project.group && <NextBuilding project={project.id} job={project.group} />}
      <div className="advice warning stack">
        <h2>There is no free photo of this roof</h2>
        <p>{project.location?.prep.error ?? 'None of the free photo collections shows it.'}</p>
        <p>You can still measure it with your own photo or drawing. The name and address are kept.</p>
        <Link to="/projects/new" state={{ start: uploadFor(project) }} className="button dark">
          Upload a photo or drawing
        </Link>
      </div>
    </div>
  )
}

export function ProjectPage() {
  const { id = '' } = useParams()
  const { data, error, loading, reload } = useLoad(
    useCallback((s: AbortSignal) => getProject(id, s), [id]),
  )
  const [goOn, setGoOn] = useState<string | null>(null)
  const project = data?.id === id ? data : null
  const status = project?.location?.prep.status
  const preparing = status === 'queued' || status === 'running'
  useEffect(() => {
    if (!preparing || loading) return
    const timer = setTimeout(reload, ASK_EVERY_MS)
    return () => clearTimeout(timer)
  }, [preparing, loading, reload])

  if (error && !(preparing && error.unreachable)) return <ProblemPage error={error} onRetry={reload} />
  if (!project) return <p className="loading">Loading…</p>
  // Who has drawn something already works on, whatever became of the preparation.
  if (preparing || (status === 'failed' && project.revision === 0 && goOn !== id)) {
    return (
      <Preparing project={project} trouble={error !== null} onChanged={reload} onGoOn={() => setGoOn(id)} />
    )
  }
  if (!project.image && project.images.length === 0) return <WithoutPhoto project={project} />
  return <Editor key={`${project.id} ${project.image?.page}`} project={project} />
}
