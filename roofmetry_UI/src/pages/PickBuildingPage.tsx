import { useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import { createFromAddress, type Building, type Nearby, type Place } from '../api/address.ts'
import { asApiError } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { MapsLink } from '../components/MapsLink.tsx'
import { Label } from '../editor/marks.tsx'
import { contains } from '../editor/outline.ts'
import { formatDistance, type Units } from '../units.ts'
import { ImageViewer } from '../viewer/ImageViewer.tsx'
import { useViewer } from '../viewer/useViewer.ts'
import type { Point } from '../viewer/view.ts'

export interface Picking {
  place: Place
  nearby: Nearby
  name: string
  units: Units
}

export function PickBuildingPage() {
  const { state } = useLocation()
  const { picking, start } = (state ?? {}) as { picking?: Picking; start?: unknown }
  if (!picking?.nearby.photo) return <Navigate to="/projects/new" replace />
  return <PickBuilding {...picking} photo={picking.nearby.photo} start={start} />
}

function PickBuilding({ place, nearby, name, units, photo, start }: Picking & {
  photo: NonNullable<Nearby['photo']>
  start: unknown
}) {
  const navigate = useNavigate()
  const viewer = useViewer(photo.width_px, photo.height_px)
  const { buildings } = nearby
  // Only an exact address may point to a building; a rough one would point to a neighbour.
  const atAddress = place.match === 'exact' ? buildings.find((b) => b.contains_point) : undefined
  const [chosen, setChosen] = useState<string | null>(atAddress?.id ?? null)
  const [clicking, setClicking] = useState(buildings.length === 0)
  const [middle, setMiddle] = useState<Point | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const farOf = (b: Building) => {
    if (b === atAddress) return 'At the address'
    return b.distance_m === 0 ? 'At this place' : `${formatDistance(b.distance_m, units)} away`
  }

  async function measure() {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const project = await createFromAddress(
        name, units, place,
        clicking ? { building_id: null, x: middle!.x, y: middle!.y } : { building_id: chosen! },
      )
      void navigate(`/projects/${project.id}`, { replace: true })
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  const ring = (b: Building) =>
    b.corners.map(viewer.toScreen).map((p) => `${p.x},${p.y}`).join(' ')
  const selected = clicking ? undefined : buildings.find((b) => b.id === chosen)
  const top = selected?.corners.reduce((a, b) => (b.y < a.y ? b : a))
  return (
    <div className="editor">
      <header className="editor-bar">
        <Link to="/projects/new" state={{ start }} aria-label="Back to the address" title="Back to the address">
          <Icon name="back" />
        </Link>
        <h1>{name}</h1>
      </header>
      <ImageViewer
        viewer={viewer}
        url={photo.url}
        cursor={clicking ? 'crosshair' : 'pointer'}
        crosshair
        tools={
          <p className="floating credit">
            Photo: {photo.attribution}. Outlines: {nearby.attribution}
          </p>
        }
        onClick={(p) => {
          if (p.x < 0 || p.y < 0 || p.x > photo.width_px || p.y > photo.height_px) return
          if (clicking) return setMiddle(p)
          const hit = buildings.find((b) => contains(b.corners, p))
          if (hit) setChosen(hit.id)
        }}
      >
        {buildings.map((b) => (
          <g key={b.id}>
            <polygon className={b === selected ? 'building chosen' : 'building'} points={ring(b)} />
            {b === selected && <polygon className="building-line" points={ring(b)} />}
          </g>
        ))}
        {selected && top && (
          <Label
            viewer={viewer}
            at={top}
            text={selected === atAddress ? place.label.split(',')[0]! : `Building ${buildings.indexOf(selected) + 1}`}
            away={{ x: 0, y: -28 }}
            className="dark"
          />
        )}
        {clicking && middle && (
          <circle className="snap-ring" cx={viewer.toScreen(middle).x} cy={viewer.toScreen(middle).y} r="14" />
        )}
      </ImageViewer>
      <aside className="panel" aria-label="Building">
        {!photo.rough && <p className="soft">Detailed aerial photo found.</p>}
        {photo.rough && (
          <div className="advice warning stack">
            <p>
              <span className="strong">This is only a rough photo.</span>{' '}
              {photo.rough_because === 'server_down'
                ? 'The photo server for this area is not answering right now, so better photos may be there later.'
                : 'There is no detailed free photo of this place.'}{' '}
              You can pick the building on it and make a rough estimate. For an exact measurement,
              use your own photo.
            </p>
            <Link
              to="/projects/new"
              state={{ start: { ...(start as object), how: 'upload', name, address: place.label, units } }}
            >
              Upload your own photo instead
            </Link>
          </div>
        )}
        {clicking ? (
          <>
            <h2>Click the middle of your building</h2>
            <p className="soft">
              {buildings.length === 0
                ? 'The map has no building outlines here. '
                : 'The map does not know every building. '}
              Click its middle on the photo. You draw its borders later.
            </p>
            {middle && <p role="status">The middle is marked. Click again to move it.</p>}
            {buildings.length > 0 && (
              <button type="button" className="button plain wide" onClick={() => setClicking(false)}>
                Back to the outlines
              </button>
            )}
          </>
        ) : (
          <>
            <h2>{atAddress ? 'Is this the right building?' : 'Which building is it?'}</h2>
            <p className="soft">
              {atAddress
                ? 'Click another building on the photo to change it.'
                : 'This is near the address. Click the right building on the photo, or choose it here.'}
            </p>
            <fieldset className="buildings" disabled={busy}>
              <legend className="hidden">Buildings nearby</legend>
              {buildings.map((b, i) => (
                <label key={b.id} className="choice">
                  <input
                    type="radio"
                    name="building"
                    checked={chosen === b.id}
                    onChange={() => setChosen(b.id)}
                  />
                  <span>
                    <span className="strong">Building {i + 1}</span> <span>{farOf(b)}</span>
                  </span>
                </label>
              ))}
            </fieldset>
            <p className="advice">
              The map outline is only a starting point. You check the borders on the photo later.
            </p>
            <button type="button" className="button plain wide" onClick={() => setClicking(true)}>
              My building has no outline
            </button>
          </>
        )}
        <p>
          <span className="soft">{place.label}</span>
          <br />
          <MapsLink lon={place.lon} lat={place.lat} />
        </p>
        <FormError message={error} />
        <button
          type="button"
          className="button dark wide"
          disabled={busy || (clicking ? !middle : !chosen)}
          onClick={() => void measure()}
        >
          {busy ? 'Starting…' : 'Measure this building'}
        </button>
      </aside>
    </div>
  )
}
