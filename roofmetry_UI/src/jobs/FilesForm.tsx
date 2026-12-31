/** Several buildings from files: each one becomes a project, then all of them one job. */
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { addBuildings, createJob } from '../api/jobs.ts'
import { createProject } from '../api/projects.ts'
import { asApiError } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import type { Start } from '../projects/start.ts'
import type { Units } from '../units.ts'
import { checkNames, MOST, MOST_LETTERS, nextName } from './jobs.ts'

interface Item {
  file: File
  label: string
  /** Set once it is uploaded, so that trying again does not send it twice. */
  project: string | null
  error: string | null
}

const isDrawing = (file: File) => /\.(pdf|dxf)$/i.test(file.name)

export function FilesForm({ start, onStart }: { start: Start; onStart: (part: Partial<Start>) => void }) {
  const navigate = useNavigate()
  const id = useId()
  const { job } = start
  const taken = job?.labels ?? []
  const least = job ? 1 : 2
  const [items, setItems] = useState<Item[]>([])
  const [checked, setChecked] = useState(false)
  const [sending, setSending] = useState<{ at: number; share: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const upload = useRef<AbortController | null>(null)
  const busy = sending !== null
  useEffect(() => () => upload.current?.abort(), [])
  const wrong = checkNames(items.map((i) => i.label), taken)
  const change = (at: number, part: Partial<Item>) =>
    setItems((all) => all.map((x, k) => (k === at ? { ...x, ...part } : x)))

  function add(files: File[]) {
    setError(null)
    setItems((all) => {
      const next = [...all]
      for (const file of files.slice(0, MOST - taken.length - all.length)) {
        next.push({ file, label: nextName([...taken, ...next.map((i) => i.label)]), project: null, error: null })
      }
      return next
    })
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setChecked(true)
    if (!job && !start.name.trim()) return setError('Give the job a name.')
    if (items.length < least) return setError(job ? 'Choose a file first.' : 'Choose at least two files, one for each building.')
    if (wrong.some(Boolean)) return
    setError(null)
    const stop = new AbortController()
    upload.current = stop
    const name = job?.name ?? start.name.trim()
    const projects = items.map((i) => i.project)
    let failed = false
    for (const [at, item] of items.entries()) {
      if (projects[at]) continue
      setSending({ at, share: 0 })
      change(at, { error: null })
      try {
        const made = await createProject(
          {
            name: `${name.slice(0, 115)} - ${item.label.trim()}`, address: start.address.trim(),
            display_units: start.units, source_kind: isDrawing(item.file) ? 'drawing' : 'photo', file: item.file,
          },
          (share) => setSending({ at, share }),
          stop.signal,
        )
        projects[at] = made.id
        change(at, { project: made.id })
      } catch (caught) {
        if (stop.signal.aborted) return
        failed = true
        change(at, { error: asApiError(caught).message })
      }
    }
    try {
      if (failed) return setError('Some files could not be used. Remove or replace them, then try again. The others are uploaded already.')
      const buildings = items.map((item, at) => ({ label: item.label.trim(), project_id: projects[at]! }))
      const made = job
        ? await addBuildings(job.id, { display_units: start.units, buildings })
        : await createJob({ name, address: start.address.trim(), display_units: start.units, buildings })
      void navigate(`/projects/jobs/${made.id}`, { replace: true })
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setSending(null)
    }
  }

  return (
    <form className="form job-files" noValidate onSubmit={(event) => void submit(event)}>
      {!job && (
        <>
          <Field
            label="Name of the job" maxLength={200} disabled={busy} value={start.name}
            onChange={(e) => onStart({ name: e.target.value })}
          />
          <Field
            label="Address" optional maxLength={500} disabled={busy} value={start.address}
            onChange={(e) => onStart({ address: e.target.value })}
          />
          <div className="field narrow">
            <label htmlFor={`${id}-units`}>Units</label>
            <select
              id={`${id}-units`} disabled={busy} value={start.units}
              onChange={(e) => onStart({ units: e.target.value as Units })}
            >
              <option value="ft">Feet and square feet</option>
              <option value="m">Metres and square metres</option>
            </select>
          </div>
        </>
      )}
      <div
        className="drop-files"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          if (!busy) add([...e.dataTransfer.files])
        }}
      >
        <p>One photo or drawing for each building. Drop them here, or choose them.</p>
        <label className={busy ? 'button plain off' : 'button plain'}>
          <Icon name="upload" /> Choose files
          <input
            type="file" className="hidden" multiple disabled={busy}
            accept=".pdf,.dxf,.png,.jpg,.jpeg,.webp,.tif,.tiff"
            onChange={(e) => {
              add([...(e.target.files ?? [])])
              e.target.value = ''
            }}
          />
        </label>
      </div>
      {items.length > 0 && (
        <ol className="file-list">
          {items.map((item, at) => (
            <li key={at}>
              <Field
                label={item.file.name} maxLength={MOST_LETTERS} disabled={busy || item.project !== null}
                value={item.label} error={item.error ?? (checked ? wrong[at] : null)}
                onChange={(e) => change(at, { label: e.target.value })}
              />
              {item.project ? (
                <span className="sent"><Icon name="check" /><span className="hidden">Uploaded</span></span>
              ) : (
                <button
                  type="button" className="icon-button" disabled={busy}
                  aria-label={`Remove ${item.file.name}`} title="Remove"
                  onClick={() => setItems(items.filter((_, k) => k !== at))}
                >
                  <Icon name="close" />
                </button>
              )}
            </li>
          ))}
        </ol>
      )}
      {sending && (
        <div className="field">
          <label htmlFor={`${id}-sent`}>File {sending.at + 1} of {items.length}</label>
          <progress id={`${id}-sent`} max={1} value={sending.share < 1 ? sending.share : undefined} />
        </div>
      )}
      <FormError message={error} />
      <div className="buttons">
        <button type="submit" className="button dark" disabled={busy}>
          {busy ? 'Uploading…' : job ? 'Add to the job' : 'Create the job'}
        </button>
        <Link to={job ? `/projects/jobs/${job.id}` : '/projects'} className="button plain">Cancel</Link>
      </div>
    </form>
  )
}
