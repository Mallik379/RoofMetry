import { useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import type { Building, Nearby } from '../api/address.ts'
import { addBuildings, createJob, type NewBuilding } from '../api/jobs.ts'
import { asApiError } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { Label } from '../editor/marks.tsx'
import { contains, middleOf } from '../editor/outline.ts'
import { checkNames, MOST, MOST_LETTERS, nextName } from '../jobs/jobs.ts'
import type { Start } from '../projects/start.ts'
import { formatDistance } from '../units.ts'
import { ImageViewer } from '../viewer/ImageViewer.tsx'
import { useViewer } from '../viewer/useViewer.ts'
import type { Point } from '../viewer/view.ts'
import type { Picking } from './PickBuildingPage.tsx'

export function PickBuildingsPage() {
  const { state } = useLocation()
  const { picking, start } = (state ?? {}) as { picking?: Picking; start?: Start }
  if (!picking?.nearby.photo || !start) return <Navigate to="/projects/new" replace />
  return <PickBuildings {...picking} photo={picking.nearby.photo} start={start} />
}

/** An outline of the map, or a place that was clicked. */
interface Spot {
  id: string
  building: Building | null
  at: Point
}

function PickBuildings({ place, nearby, name, units, photo, start }: Picking & {
  photo: NonNullable<Nearby['photo']>
  start: Start
}) {
  const navigate = useNavigate()
  const viewer = useViewer(photo.width_px, photo.height_px)
  const { job } = start
  const taken = job?.labels ?? []
  const [clicked, setClicked] = useState<Point[]>([])
  const spots: Spot[] = [
    ...nearby.buildings.map((building) => ({ id: building.id, building, at: middleOf(building.corners) })),
    ...clicked.map((at, i) => ({ id: `clicked ${i}`, building: null, at })),
  ]
  // In the order they were picked, which gives them their numbers.
  const [picked, setPicked] = useState<{ id: string; label: string }[]>([])
  const [clicking, setClicking] = useState(nearby.buildings.length === 0)
  const [on, setOn] = useState<string | null>(null)
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const list = useRef<HTMLOListElement>(null)
  const done = useRef<HTMLButtonElement>(null)
  const wrong = checkNames(picked.map((p) => p.label), taken)
  const least = job ? 1 : 2
  const full = picked.length + taken.length >= MOST

  const row = (id: string) => list.current?.querySelector<HTMLElement>(`[data-spot="${CSS.escape(id)}"]`)
  /** The name field appears with the next drawing of the page. */
  const toName = (id: string) =>
    requestAnimationFrame(() => {
      const input = row(id)?.querySelector<HTMLInputElement>('input[type=text]')
      input?.focus()
      input?.select()
    })

  function pick(id: string) {
    if (!picked.some((p) => p.id === id)) {
      if (full) return
      setPicked([...picked, { id, label: nextName([...taken, ...picked.map((p) => p.label)]) }])
    }
    setOn(id)
    toName(id)
  }

  /** Enter after a name: to the next building that is not picked yet. */
  function goOn(from: string) {
    const at = spots.findIndex((s) => s.id === from)
    const open = (s: Spot) => !picked.some((p) => p.id === s.id)
    const next = [...spots.slice(at + 1), ...spots.slice(0, at)].find(open)
    if (next) row(next.id)?.querySelector<HTMLElement>('input[type=checkbox]')?.focus()
    else done.current?.focus()
  }

  async function begin() {
    if (busy) return
    setChecked(true)
    const bad = wrong.findIndex(Boolean)
    if (bad >= 0) return toName(picked[bad]!.id)
    setBusy(true)
    setError(null)
    const buildings = picked.map(({ id, label }): NewBuilding => {
      const spot = spots.find((s) => s.id === id)!
      return { label: label.trim(), ...(spot.building ? { building_id: id } : { x: spot.at.x, y: spot.at.y }) }
    })
    try {
      const made = job
        ? await addBuildings(job.id, { display_units: units, place, buildings })
        : await createJob({ name, address: place.label, display_units: units, place, buildings })
      void navigate(`/projects/jobs/${made.id}`, { replace: true })
    } catch (caught) {
      setError(asApiError(caught).message)
      setBusy(false)
    }
  }

  const ring = (b: Building) => b.corners.map(viewer.toScreen).map((p) => `${p.x},${p.y}`).join(' ')
  const nameOf = (spot: Spot, i: number) =>
    spot.building
      ? `Outline ${i + 1}, ${spot.building.distance_m === 0 ? 'at this place' : `${formatDistance(spot.building.distance_m, units)} away`}`
      : 'Clicked by you'
  return (
    <div className="editor">
      <header className="editor-bar">
        <Link to="/projects/new" state={{ start }} aria-label="Back to the address" title="Back to the address">
          <Icon name="back" />
        </Link>
        <h1>{job?.name ?? name}</h1>
      </header>
      <ImageViewer
        viewer={viewer}
        url={photo.url}
        cursor={clicking ? 'crosshair' : 'pointer'}
        crosshair
        tools={<p className="floating credit">Photo: {photo.attribution}. Outlines: {nearby.attribution}</p>}
        onClick={(p) => {
          if (p.x < 0 || p.y < 0 || p.x > photo.width_px || p.y > photo.height_px || busy) return
          const hit = nearby.buildings.find((b) => contains(b.corners, p))
          if (hit) return pick(hit.id)
          if (!clicking || full) return
          setClicked([...clicked, p])
          pick(`clicked ${clicked.length}`)
        }}
      >
        {spots.map((s) => {
          const order = picked.findIndex((p) => p.id === s.id)
          const at = viewer.toScreen(s.at)
          return (
            <g key={s.id}>
              {s.building && (
                <polygon className={`building${order >= 0 ? ' chosen' : ''}${on === s.id ? ' on' : ''}`} points={ring(s.building)} />
              )}
              {!s.building && order >= 0 && <circle className="snap-ring" cx={at.x} cy={at.y} r="22" />}
              {order >= 0 && (
                <g className="letter" transform={`translate(${at.x} ${at.y})`}>
                  <circle r="16" />
                  <text textAnchor="middle" dominantBaseline="central">{order + 1}</text>
                </g>
              )}
              {on === s.id && order >= 0 && (
                <Label viewer={viewer} at={s.at} text={picked[order]!.label || '…'} away={{ x: 0, y: -34 }} className="dark" />
              )}
            </g>
          )
        })}
      </ImageViewer>
      <aside className="panel" aria-label="Buildings">
        {photo.rough && (
          <p className="advice">This is only a rough photo. The roofs measured on it are rough estimates.</p>
        )}
        <h2>Which buildings?</h2>
        <p className="soft">
          Click them on the photo in the order you want, and name each one. With the keyboard: Space
          picks a building, then type its name, and Enter goes to the next.
        </p>
        <p role="status">
          {picked.length === 1 ? '1 building' : `${picked.length} buildings`} picked{full && `. A job has at most ${MOST}`}
        </p>
        <ol className="pick-list" ref={list} aria-label="Buildings on the photo">
          {spots.map((s, i) => {
            const order = picked.findIndex((p) => p.id === s.id)
            const mine = picked[order]
            if (!s.building && !mine) return null
            const problem = checked ? wrong[order] : null
            return (
              <li key={s.id} data-spot={s.id} onFocus={() => setOn(s.id)} className={on === s.id ? 'on' : ''}>
                <label>
                  <input
                    type="checkbox"
                    disabled={busy || (full && !mine)}
                    checked={mine !== undefined}
                    onChange={(e) => (e.target.checked ? pick(s.id) : setPicked(picked.filter((p) => p.id !== s.id)))}
                  />
                  {nameOf(s, i)}
                </label>
                {mine && (
                  <>
                    <input
                      type="text"
                      aria-label={`Name of building ${order + 1}`}
                      maxLength={MOST_LETTERS}
                      disabled={busy}
                      aria-invalid={problem ? true : undefined}
                      value={mine.label}
                      onChange={(e) => setPicked(picked.map((p) => (p === mine ? { ...p, label: e.target.value } : p)))}
                      onKeyDown={(e) => {
                        if (e.key !== 'Enter' || e.nativeEvent.isComposing) return
                        e.preventDefault()
                        goOn(s.id)
                      }}
                    />
                    {problem && <p className="field-error">{problem}</p>}
                  </>
                )}
              </li>
            )
          })}
        </ol>
        <button
          type="button" className="button plain wide" aria-pressed={clicking} disabled={busy}
          onClick={() => setClicking(!clicking)}
        >
          Mark a building without an outline
        </button>
        {clicking && <p role="status">Click the middle of the building on the photo. You draw its borders later.</p>}
        <p className="soft">
          The photo shows what lies within {formatDistance(60, units)} of {place.label}. Buildings farther
          away can be added to the job later, with another address.
        </p>
        <FormError message={error} />
        <button
          ref={done} type="button" className="button dark wide" disabled={busy || picked.length < least}
          onClick={() => void begin()}
        >
          {busy ? 'Starting…' : job ? 'Add to the job' : `Measure ${picked.length === 1 ? '1 building' : `${picked.length || 'these'} buildings`}`}
        </button>
        {!job && picked.length === 1 && <p className="soft">A job needs at least two buildings.</p>}
      </aside>
    </div>
  )
}
