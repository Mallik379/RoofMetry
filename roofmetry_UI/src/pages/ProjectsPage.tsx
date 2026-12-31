import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { listJobs } from '../api/jobs.ts'
import { listProjects, type ProjectSummary } from '../api/projects.ts'
import { useLoad } from '../api/useLoad.ts'
import { Icon } from '../components/Icon.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { RoofPicture } from '../components/RoofPicture.tsx'
import { formatChange } from '../dates.ts'
import { DeleteDialog } from '../projects/DeleteDialog.tsx'
import { formatArea } from '../units.ts'

const PREPARING_EVERY_MS = 5000

const isPreparing = (p: ProjectSummary) =>
  p.prep_status === 'queued' || p.prep_status === 'running'

function statusOf(p: ProjectSummary): string {
  if (isPreparing(p)) return 'Preparing'
  if (p.prep_status === 'failed' && p.revision === 0) return 'Not prepared'
  return p.status === 'confirmed' ? 'Confirmed' : 'Draft'
}

type Show = 'all' | ProjectSummary['status']

function FirstProject() {
  return (
    <section className="first-project">
      <div>
        <h2>Measure your first roof</h2>
        <p>
          Type its address, or upload a photo taken from straight above or a drawing. Then you check
          the borders and get the measurements.
        </p>
        <Link to="/projects/new" className="button dark">
          <Icon name="plus" />
          New project
        </Link>
      </div>
      <RoofPicture />
    </section>
  )
}

function secondLine({ address, image }: ProjectSummary): string {
  if (address) return address
  if (!image) return ''
  const kind = image.source_kind === 'photo' ? 'Photo' : 'Drawing'
  return image.page_count > 1 ? `${kind}, page ${image.page} of ${image.page_count}` : kind
}

function Row({ project, onDelete }: { project: ProjectSummary; onDelete: () => void }) {
  return (
    <tr>
      <td>
        <div className="project-name">
          <span className="project-kind">
            <Icon name={project.image?.source_kind === 'drawing' ? 'drawing' : 'photo'} size={28} />
          </span>
          <div>
            <Link to={`/projects/${project.id}`}>{project.name}</Link>
            <p className="soft">{secondLine(project)}</p>
          </div>
        </div>
      </td>
      <td>
        <span className={`badge ${project.status}`}>
          {statusOf(project)}
        </span>
      </td>
      <td className="right strong">
        {project.area_m2 === null
          ? 'Not available yet'
          : formatArea(project.area_m2, project.display_units)}
      </td>
      <td className="right soft">{formatChange(project.updated_at)}</td>
      <td className="right">
        <button
          type="button"
          className="icon-button"
          aria-label={`Delete ${project.name}`}
          title="Delete"
          onClick={onDelete}
        >
          <Icon name="trash" />
        </button>
      </td>
    </tr>
  )
}

export function ProjectsPage() {
  const { data, error, loading, reload } = useLoad(listProjects)
  const waiting = data?.some(isPreparing) ?? false
  useEffect(() => {
    if (!waiting || loading) return
    const timer = setTimeout(reload, PREPARING_EVERY_MS)
    return () => clearTimeout(timer)
  }, [waiting, loading, reload])
  const jobs = useLoad(listJobs)
  const [search, setSearch] = useState('')
  const [show, setShow] = useState<Show>('all')
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  const words = search.toLowerCase().split(/\s+/).filter(Boolean)
  const found = data?.filter(
    (p) =>
      (show === 'all' || p.status === show) &&
      words.every((word) => `${p.name} ${p.address}`.toLowerCase().includes(word)),
  )

  const shownJobs = (jobs.data ?? []).filter((j) =>
    words.every((word) => `${j.name} ${j.address}`.toLowerCase().includes(word)))

  return (
    <div className="page">
      <h1 ref={heading} tabIndex={-1}>
        Projects
      </h1>
      {!found && <p role="status">Loading…</p>}
      {data?.length === 0 && <FirstProject />}
      {found && data!.length > 0 && (
        <>
          <div className="list-tools">
            <span className="search">
              <Icon name="search" />
              <input
                type="search"
                aria-label="Search by name or address"
                placeholder="Search by name or address"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </span>
            <label>
              Show{' '}
              <select value={show} onChange={(e) => setShow(e.target.value as Show)}>
                <option value="all">All projects</option>
                <option value="draft">Drafts</option>
                <option value="confirmed">Confirmed</option>
              </select>
            </label>
          </div>
          {jobs.error && (
            <p className="advice" role="alert">
              The jobs with several buildings could not be loaded.{' '}
              <button type="button" className="button plain" onClick={jobs.reload}>Try again</button>
            </p>
          )}
          {shownJobs.length > 0 && (
            <section className="jobs" aria-label="Jobs with several buildings">
              <h2>Jobs with several buildings</h2>
              <ul>
                {shownJobs.map((j) => (
                  <li key={j.id}>
                    <Link to={`/projects/jobs/${j.id}`}>{j.name}</Link>
                    <span className="soft">{j.address}</span>
                    <span>{j.confirmed} of {j.buildings} confirmed</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {found.length === 0 ? (
            <p role="status">No project matches. Try another word, or show all projects.</p>
          ) : (
            <div className="table-scroll">
              <table className="projects">
                <thead>
                  <tr>
                    <th scope="col">Project</th>
                    <th scope="col">Status</th>
                    <th scope="col" className="right">
                      Roof area
                    </th>
                    <th scope="col" className="right">
                      Last change
                    </th>
                    <th scope="col">
                      <span className="hidden">Delete</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {found.map((p) => (
                    <Row key={p.id} project={p} onDelete={() => setDeleting(p)} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {deleting && (
        <DeleteDialog
          project={deleting}
          onKeep={() => setDeleting(null)}
          onDeleted={() => {
            setDeleting(null)
            reload()
            heading.current?.focus() // the button that opened the question is gone
          }}
        />
      )}
    </div>
  )
}
