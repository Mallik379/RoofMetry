import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { createProject, type NewProject } from '../api/projects.ts'
import { asApiError } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { FilePicker } from '../projects/FilePicker.tsx'
import type { Units } from '../units.ts'

const KINDS = [
  { value: 'photo', name: 'Photo', about: 'Taken from straight above' },
  { value: 'drawing', name: 'Drawing', about: 'Plan or scan, PDF or image' },
] as const

export function NewProjectPage() {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [address, setAddress] = useState('')
  const [units, setUnits] = useState<Units>('ft')
  const [kind, setKind] = useState<NewProject['source_kind']>('photo')
  const [file, setFile] = useState<File | null>(null)
  const [sent, setSent] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const upload = useRef<AbortController | null>(null)
  const busy = sent !== null
  useEffect(() => () => upload.current?.abort(), [])

  function choose(chosen: File) {
    setFile(chosen)
    setError(null)
    // A PDF is nearly always a drawing. The person can still change it.
    if (/\.pdf$/i.test(chosen.name)) setKind('drawing')
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (!name.trim()) return setError('Give the project a name.')
    if (!file) return setError('Choose a photo or a drawing first.')
    setError(null)
    setSent(0)
    const stop = new AbortController()
    upload.current = stop
    try {
      const project = await createProject(
        { name: name.trim(), address: address.trim(), display_units: units, source_kind: kind, file },
        setSent,
        stop.signal,
      )
      const choosePage = (project.image?.page_count ?? 1) > 1
      void navigate(`/projects/${project.id}${choosePage ? '/page' : ''}`, { replace: true })
    } catch (caught) {
      if (stop.signal.aborted) return
      setError(asApiError(caught).message)
      setSent(null)
    }
  }

  return (
    <div className="page">
      <h1>New project</h1>
      <form className="new-project" noValidate onSubmit={(event) => void submit(event)}>
        <div className="form">
          <Field
            label="Name"
            required
            maxLength={200}
            disabled={busy}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <Field
            label="Address"
            optional
            maxLength={500}
            disabled={busy}
            value={address}
            onChange={(e) => setAddress(e.target.value)}
          />
          <fieldset disabled={busy}>
            <legend>Is this a drawing or a photo?</legend>
            <div className="choices">
              {KINDS.map((k) => (
                <label key={k.value} className="choice">
                  <Icon name={k.value} size={32} />
                  <span>
                    <span className="strong">{k.name}</span>
                    <span className="soft">{k.about}</span>
                  </span>
                  <input
                    type="radio"
                    name="kind"
                    aria-label={k.name}
                    checked={kind === k.value}
                    onChange={() => setKind(k.value)}
                  />
                </label>
              ))}
            </div>
          </fieldset>
          <div className="field narrow">
            <label htmlFor="units">Units</label>
            <select
              id="units"
              disabled={busy}
              value={units}
              onChange={(e) => setUnits(e.target.value as Units)}
            >
              <option value="ft">Feet and square feet</option>
              <option value="m">Metres and square metres</option>
            </select>
          </div>
          {kind === 'photo' && (
            <div className="advice">
              <p className="strong">For the clearest borders</p>
              <p>
                Use a photo taken from straight above. A bright, cloudy day gives the clearest
                borders.
              </p>
            </div>
          )}
          {busy && (
            <div className="field">
              <label htmlFor="sent">
                {sent < 1 ? `Uploading, ${Math.floor(sent * 100)}%` : 'Uploaded. Reading the file…'}
              </label>
              <progress id="sent" max={1} value={sent < 1 ? sent : undefined} />
            </div>
          )}
          <FormError message={error} />
          <div className="buttons">
            <button type="submit" className="button dark" disabled={busy}>
              Create project
            </button>
            <Link to="/projects" className="button plain">
              Cancel
            </Link>
          </div>
        </div>
        <FilePicker file={file} disabled={busy} onChoose={choose} />
      </form>
    </div>
  )
}
