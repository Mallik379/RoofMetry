import { useState } from 'react'
import { Link } from 'react-router'
import { imageUrl, prepareAgain, type ProjectDetail } from '../api/projects.ts'
import { asApiError } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { NextBuilding } from '../jobs/NextBuilding.tsx'
import { uploadFor } from './start.ts'

function photosFound({ images }: ProjectDetail): string {
  const years = images.flatMap((i) => i.captured_to?.slice(0, 4) ?? []).sort()
  const [first, last] = [years[0], years.at(-1)]
  const count = `${images.length} ${images.length === 1 ? 'photo' : 'photos'} found`
  if (!first) return count
  return first === last ? `${count}, from ${first}` : `${count}, from ${first} to ${last}`
}

const STEPS = [
  { id: 'photos', name: 'Collecting photos', about: 'Free aerial photos of this roof' },
  { id: 'heights', name: 'Reading roof heights', about: 'They give the pitch of each section' },
  { id: 'drawing', name: 'Drawing the roof', about: 'You check it in the next step' },
]

/** The three steps while an address project is prepared, or what went wrong. */
export function Preparing({ project, trouble, onChanged, onGoOn }: {
  project: ProjectDetail
  /** The server did not answer the last question. */
  trouble: boolean
  onChanged: () => void
  onGoOn: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const { label, prep } = project.location!
  const failed = prep.status === 'failed'
  const at = Math.max(STEPS.findIndex((s) => s.id === prep.step), 0)
  const shown = project.images.find((i) => i.selected)

  async function again() {
    setBusy(true)
    setError(null)
    try {
      await prepareAgain(project.id)
    } catch (caught) {
      const known = asApiError(caught)
      // Started already, perhaps in another tab: then there is nothing to complain about.
      if (known.code !== 'already_preparing') setError(known.message)
    } finally {
      setBusy(false)
      onChanged()
    }
  }

  return (
    <div className="preparing">
      <header className="editor-bar">
        <Link to="/projects" aria-label="Back to the projects" title="Back to the projects">
          <Icon name="back" />
        </Link>
        <h1>{project.name}</h1>
      </header>
      <div>
        {project.group && <NextBuilding project={project.id} job={project.group} />}
        <h2>
          {failed ? 'Preparing' : 'Measuring'} {label.split(',')[0]} {failed && 'did not work'}
        </h2>
        <ol className="prep-steps">
          {STEPS.map((s, i) => {
            const state = i < at ? 'done' : i > at ? 'later' : failed ? 'failed' : 'now'
            const words = { done: 'Done', now: 'Working on it', later: 'Not started', failed: 'Failed' }
            return (
              <li key={s.id} className={state} aria-current={state === 'now' ? 'step' : undefined}>
                <span className="prep-sign">
                  {state === 'done' && <Icon name="check" />}
                  {state === 'failed' && <span aria-hidden="true">!</span>}
                </span>
                <span>
                  <span className="strong">{s.name}</span>
                  <span className="hidden">: {words[state]}</span>
                  <br />
                  <span className="soft">
                    {s.id === 'photos' && state === 'done' ? photosFound(project) : s.about}
                  </span>
                </span>
              </li>
            )
          })}
        </ol>
        {failed ? (
          <>
            <p className="advice blocker" role="alert">
              {prep.error ?? 'Something went wrong while preparing this project.'}
            </p>
            <FormError message={error} />
            <div className="buttons">
              <button type="button" className="button dark" disabled={busy} onClick={() => void again()}>
                Try again
              </button>
              {project.images.length > 0 && (
                <button type="button" className="button plain" onClick={onGoOn}>
                  Go on and draw it yourself
                </button>
              )}
              {project.images.length === 0 && (
                <Link to="/projects/new" state={{ start: uploadFor(project) }} className="button plain">
                  Upload a photo or drawing
                </Link>
              )}
              <Link to="/projects" className="button plain">
                Back to projects
              </Link>
            </div>
          </>
        ) : (
          <>
            {prep.status === 'queued' && <p>This project is waiting for its turn.</p>}
            {trouble && <p role="alert">The server is not answering. Trying again…</p>}
            <p>You can leave this page. The project stays in your list.</p>
            <Link to="/projects" className="button plain">
              Back to projects
            </Link>
          </>
        )}
      </div>
      <figure>
        {shown && (
          <>
            <img src={imageUrl(project)} alt="The photo of this roof" />
            <figcaption className="floating credit">Photo: {shown.attribution}</figcaption>
          </>
        )}
      </figure>
    </div>
  )
}
