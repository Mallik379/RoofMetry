import { useId, useState, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import type { Opening, WallSide } from '../api/takeoffs.ts'
import { Dialog } from '../components/Dialog.tsx'
import { Field } from '../components/Field.tsx'
import { Icon } from '../components/Icon.tsx'
import { useEditor, useTool } from '../editor/context.ts'
import { readLength, writeLength } from '../editor/lengths.ts'
import { formatArea, type Units } from '../units.ts'
import { NumberField, Options, ProductFrame, type Work } from './parts.tsx'
import { layOut, LONG, nameOfSide, turnOpenings } from './takeoff.ts'

const DIRECTIONS = [
  'To the top', 'To the top right', 'To the right', 'To the bottom right', 'To the bottom',
  'To the bottom left', 'To the left', 'To the top left',
]

export const SidingStep = () => (
  <ProductFrame
    product="siding"
    title="Siding"
    about="The app places walls under the edge of the roof and works out their area for each side."
    start="Work out the siding"
    first="net"
    note="Every siding value is an estimate. Walls are placed under the roof edge. Porches and brick are not separated."
  >
    {(work) => <Siding {...work} />}
  </ProductFrame>
)

function Siding({ takeoff, options, change }: Work<'siding'>) {
  const { project, state, tools } = useEditor()
  const units = project.display_units
  const northId = useId()
  const [adding, setAdding] = useState(false)
  const sides = takeoff.result.drawing.sides ?? []
  const { north_deg: north, openings } = options
  useTool({ cursor: 'default' })

  return (
    <>
      {tools && createPortal(<Walls sides={sides} openings={openings} units={units} />, tools)}
      <Options>
        <NumberField
          label="Height to the eave" value={options.eave_height_m} unit={LONG[units]} range={{ min: 0, max: 60, above: true }}
          optional
          hint={project.location ? 'Leave it empty to use the roof heights.' : 'From the ground to the edge of the roof.'}
          onChange={(v) => change({ eave_height_m: v })}
        />
        {!project.location && (
          <div className="field">
            <label htmlFor={northId}>Which way is north on the picture?</label>
            <select
              id={northId}
              value={north ?? ''}
              onChange={(e) => {
                const now = e.target.value === '' ? null : Number(e.target.value)
                change({ north_deg: now, openings: turnOpenings(openings, state.outline, north, now) })
              }}
            >
              <option value="">I do not know</option>
              {DIRECTIONS.map((name, i) => <option key={name} value={i * 45}>{name}</option>)}
              {north !== null && north % 45 !== 0 && <option value={north}>{north} degrees</option>}
            </select>
          </div>
        )}
        <h3>Windows and doors</h3>
        {openings.length > 0 && (
          <ul className="openings">
            {openings.map((o, i) => {
              const words = `${o.count} × ${writeLength(o.width_m, units)} by ${writeLength(o.height_m, units)}`
              return (
                <li key={i}>
                  <span><b>{nameOfSide(o.side)}</b> {words}</span>
                  <button
                    type="button"
                    aria-label={`Remove ${nameOfSide(o.side)}, ${words}`}
                    onClick={() => change({ openings: openings.filter((_, k) => k !== i) })}
                  >
                    <Icon name="close" size={16} />
                  </button>
                </li>
              )
            })}
          </ul>
        )}
        <button type="button" className="button plain wide" disabled={sides.length === 0} onClick={() => setAdding(true)}>
          <Icon name="plus" /> Add an opening
        </button>
        {sides.length === 0 && <p className="soft">Type the height first. Then the walls are known.</p>}
      </Options>
      {adding && (
        <AddOpening
          sides={sides.map((s) => s.side)}
          units={units}
          onClose={() => setAdding(false)}
          onAdd={(o) => {
            change({ openings: [...openings, o] })
            setAdding(false)
          }}
        />
      )}
    </>
  )
}

/** The sides of the house as seen from outside, all in the same scale. */
function Walls({ sides, openings, units }: { sides: WallSide[]; openings: Opening[]; units: Units }) {
  if (sides.length === 0) {
    return <div className="walls"><p className="soft">The walls are drawn here once the height to the eave is known.</p></div>
  }
  const walls = sides.flatMap((s) => s.walls)
  const width = Math.max(...walls.map((w) => w.x1))
  const height = Math.max(...walls.flatMap((w) => [w.left, w.right]))
  const room = width * 0.04
  return (
    <div className="walls">
      {sides.map((side) => {
        const net = formatArea(Math.max(side.gross_m2 - side.openings_m2, 0), units)
        const name = nameOfSide(side.side)
        return (
          <figure key={side.side}>
            <svg viewBox={`${-room} ${-height - room} ${width + 2 * room} ${height + 2 * room}`} role="img" aria-label={`${name}, ${net}`}>
              {side.walls.map((w) => (
                <polygon
                  key={w.edge}
                  className="wall"
                  points={`${w.x0},${-w.bottom} ${w.x0},${-w.left} ${w.x1},${-w.right} ${w.x1},${-w.bottom}`}
                />
              ))}
              {layOut(openings, side).map((o, i) => (
                <rect key={i} className="opening" x={o.x} y={-o.y - o.height} width={o.width} height={o.height} />
              ))}
              <line className="ground" x1={-room} x2={width + room} y1="0" y2="0" />
            </svg>
            <figcaption><b>{name}</b> <span>{net}</span></figcaption>
          </figure>
        )
      })}
      {openings.length > 0 && <p className="soft">Where windows and doors stand is only an example. Their sizes are yours.</p>}
    </div>
  )
}

interface AddProps {
  sides: string[]
  units: Units
  onClose: () => void
  onAdd: (opening: Opening) => void
}

function AddOpening({ sides, units, onClose, onAdd }: AddProps) {
  const id = useId()
  const [side, setSide] = useState(sides[0]!)
  const [width, setWidth] = useState('')
  const [height, setHeight] = useState('')
  const [count, setCount] = useState('1')
  const [checked, setChecked] = useState(false)
  const [w, h] = [readLength(width, units), readLength(height, units)]
  const limit = (read: ReturnType<typeof readLength>, most: number) =>
    !read.ok ? read.message : read.m > most ? `At most ${writeLength(most, units)}.` : null
  const wrong = {
    width: limit(w, 50),
    height: limit(h, 20),
    count: /^\d{1,3}$/.test(count.trim()) && Number(count) >= 1 && Number(count) <= 500 ? null : 'Type a whole number from 1 to 500.',
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    setChecked(true)
    if (!w.ok || !h.ok || wrong.width || wrong.height || wrong.count) return
    onAdd({ side, width_m: w.m, height_m: h.m, count: Number(count) })
  }

  return (
    <Dialog title="Add an opening" onCancel={onClose}>
      <form className="form" noValidate onSubmit={submit}>
        <div className="field">
          <label htmlFor={id}>Side</label>
          <select id={id} value={side} data-first-focus onChange={(e) => setSide(e.target.value)}>
            {sides.map((s) => <option key={s} value={s}>{nameOfSide(s)}</option>)}
          </select>
        </div>
        <Field
          label={`Width in ${units === 'ft' ? 'feet' : 'metres'}`} autoComplete="off" value={width}
          error={checked ? wrong.width : null} onChange={(e) => setWidth(e.target.value)}
        />
        <Field
          label={`Height in ${units === 'ft' ? 'feet' : 'metres'}`} autoComplete="off" value={height}
          error={checked ? wrong.height : null} onChange={(e) => setHeight(e.target.value)}
        />
        <Field
          label="How many of this size" inputMode="numeric" autoComplete="off" value={count}
          error={checked ? wrong.count : null} onChange={(e) => setCount(e.target.value)}
        />
        <div className="buttons">
          <button type="submit" className="button dark">Add</button>
          <button type="button" className="button plain" onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Dialog>
  )
}
