import { useCallback, useState } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router'
import { changePage, getProject, imageUrl, type ProjectDetail } from '../api/projects.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'

export function ChoosePagePage() {
  const { id = '' } = useParams()
  const { data, error, reload } = useLoad(useCallback((s: AbortSignal) => getProject(id, s), [id]))
  const [changed, setChanged] = useState<ProjectDetail | null>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const navigate = useNavigate()
  const project = changed ?? data

  if (error) return <ProblemPage error={error} onRetry={reload} />
  if (!project) return <p className="loading">Loading…</p>
  const image = project.image
  if (!image || image.page_count < 2 || project.revision > 0) {
    return <Navigate to={`/projects/${id}`} replace />
  }

  async function show(page: number) {
    if (busy !== null || page === image?.page) return
    setBusy(page)
    setProblem(null)
    try {
      setChanged(await changePage(id, page))
    } catch (caught) {
      setProblem(asApiError(caught).message)
    }
    setBusy(null)
  }

  return (
    <div className="page">
      <div>
        <h1>Which page shows the roof?</h1>
        <p className="soft">
          {image.file_name} has {image.page_count} pages. The page is fixed once you start drawing.
        </p>
      </div>
      <div className="choose-page">
        <div className="page-view" aria-busy={busy !== null}>
          <img src={imageUrl(project)} alt={`Page ${image.page}`} />
        </div>
        <div>
          <div className="page-list" role="group" aria-label="Pages">
            {Array.from({ length: image.page_count }, (_, i) => i + 1).map((page) => (
              <button
                key={page}
                type="button"
                aria-pressed={page === image.page}
                onClick={() => void show(page)}
              >
                Page {page}
              </button>
            ))}
          </div>
          <p role="status">{busy === null ? '' : `Opening page ${busy}…`}</p>
          <FormError message={problem} />
          <button
            type="button"
            className="button dark wide"
            disabled={busy !== null}
            onClick={() => void navigate(`/projects/${id}`)}
          >
            Use page {image.page}
          </button>
        </div>
      </div>
    </div>
  )
}
