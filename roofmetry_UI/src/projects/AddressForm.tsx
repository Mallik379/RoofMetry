import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApiError } from '../api/client.ts'
import { findBuildings, searchAddress, type Place } from '../api/address.ts'
import { asApiError } from '../api/useLoad.ts'
import { Field, FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import type { Units } from '../units.ts'
import type { Picking } from '../pages/PickBuildingPage.tsx'
import type { Start } from './start.ts'

function NoPhoto({ down, onUpload }: { down: string | null; onUpload?: () => void }) {
  if (down) {
    return (
      <div className="advice warning stack" role="alert">
        <h2>No photo can be shown right now</h2>
        <p>{down}</p>
        {onUpload ? (
          <button type="button" className="button dark" onClick={onUpload}>
            <Icon name="upload" />
            Upload a photo or drawing
          </button>
        ) : (
          <p>You can also add a file for each building: choose that above.</p>
        )}
      </div>
    )
  }
  return (
    <div className="advice warning stack" role="alert">
      <h2>There is no free photo of this place</h2>
      <p>
        The address was found, but none of the free photo collections covers it. You can still
        measure this roof with your own photo or drawing.
      </p>
      <p>The name and address are kept.</p>
      {onUpload ? (
        <button type="button" className="button dark" onClick={onUpload}>
          <Icon name="upload" />
          Upload a photo or drawing
        </button>
      ) : (
        <p>Choose “Add a file for each building” above.</p>
      )}
    </div>
  )
}

export function AddressForm({ start, onStart }: { start: Start; onStart: (part: Partial<Start>) => void }) {
  const navigate = useNavigate()
  const { job } = start
  const several = start.how === 'several'
  const [found, setFound] = useState<{ matches: Place[]; note: string | null } | null>(null)
  const [place, setPlace] = useState<Place | null>(null)
  const [busy, setBusy] = useState<'search' | 'buildings' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [noPhoto, setNoPhoto] = useState(false)
  const [down, setDown] = useState<string | null>(null)

  async function find(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const text = start.address.trim()
    setFound(null)
    setPlace(null)
    setNoPhoto(false)
    setDown(null)
    if (!text) return setError('Type the address of the roof.')
    setError(null)
    setBusy('search')
    try {
      const answer = await searchAddress(text)
      setFound(answer)
      setPlace(answer.matches[0] ?? null)
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(null)
    }
  }

  async function next(event: FormEvent) {
    event.preventDefault()
    if (busy || !place) return
    setError(null)
    setNoPhoto(false)
    setDown(null)
    setBusy('buildings')
    try {
      const nearby = await findBuildings(place)
      if (!nearby.photo) return setNoPhoto(true)
      const name = job?.name ?? (start.name.trim() || place.label.split(',')[0]!)
      const picking: Picking = { place, nearby, name, units: start.units }
      // Going back finds the form as it was left.
      void navigate('.', { replace: true, state: { start } })
      void navigate(several ? '/projects/new/buildings' : '/projects/new/building', { state: { picking, start } })
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === 'source_down') setDown(caught.message)
      else setError(asApiError(caught).message)
    } finally {
      setBusy(null)
    }
  }

  const count = found?.matches.length ?? 0
  return (
    <div className="address-form">
      <div className="form">
        <form noValidate className="find-line" onSubmit={(event) => void find(event)}>
          <Field
            label="Address of the roof"
            maxLength={100}
            autoComplete="off"
            value={start.address}
            onChange={(e) => onStart({ address: e.target.value })}
          />
          <button type="submit" className="button plain" disabled={busy !== null}>
            <Icon name="search" />
            {busy === 'search' ? 'Searching…' : 'Find'}
          </button>
        </form>
        {found && (
          <form className="form" noValidate onSubmit={(event) => void next(event)}>
            <fieldset disabled={busy !== null}>
              <legend role="status">{count === 1 ? '1 place matches' : `${count} places match`}</legend>
              <div className="places">
                {found.matches.map((m, i) => (
                  <label key={i} className="choice">
                    <input
                      type="radio"
                      name="place"
                      aria-label={m.label}
                      checked={place === m}
                      onChange={() => {
                        setPlace(m)
                        setNoPhoto(false)
                        setDown(null)
                      }}
                    />
                    <span>
                      <span className="strong">{m.label}</span>
                      <span className="soft">
                        {m.match === 'exact'
                          ? 'Exact address'
                          : 'This is near the address. Pick the right building in the next step.'}
                      </span>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
            {found.note && <p className="advice">{found.note}</p>}
            {(noPhoto || down) && (
              <NoPhoto
                down={down}
                onUpload={several ? undefined : () => onStart({ how: 'upload', address: place?.label ?? start.address })}
              />
            )}
            {!noPhoto && (
              <>
                {!job && (
                  <Field
                    label={several ? 'Name of the job' : 'Project name'}
                    hint={`Left empty, the ${several ? 'job' : 'project'} is named after the address.`}
                    maxLength={200}
                    value={start.name}
                    onChange={(e) => onStart({ name: e.target.value })}
                  />
                )}
                {!job && <div className="field narrow">
                  <label htmlFor="address-units">Units</label>
                  <select
                    id="address-units"
                    value={start.units}
                    onChange={(e) => onStart({ units: e.target.value as Units })}
                  >
                    <option value="ft">Feet and square feet</option>
                    <option value="m">Metres and square metres</option>
                  </select>
                </div>}
                <div className="buttons">
                  <button type="submit" className="button dark" disabled={busy !== null || !place}>
                    {busy === 'buildings' ? 'Looking for buildings…' : down ? 'Try again' : several ? 'Next, pick the buildings' : 'Next, pick the building'}
                  </button>
                  <Link to={job ? `/projects/jobs/${job.id}` : '/projects'} className="button plain">
                    Cancel
                  </Link>
                </div>
              </>
            )}
          </form>
        )}
        <FormError message={error} />
      </div>
      <section className="next-steps">
        <h2>What happens next</h2>
        <ol>
          <li>{several ? 'You click the buildings on an aerial photo and name them.' : 'You click the building on an aerial photo.'}</li>
          <li>The app collects the free photos of {several ? 'each' : 'that'} roof and picks the clearest one.</li>
          <li>It draws the borders and calculates a first estimate.</li>
          <li>You check the borders, correct them and confirm.</li>
        </ol>
        <p className="soft">
          Free photos do not cover every place. Where there are none, you can upload your own.
        </p>
      </section>
    </div>
  )
}
