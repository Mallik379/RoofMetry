import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { Icon } from '../components/Icon.tsx'
import type { ClickMods } from '../viewer/ImageViewer.tsx'
import type { Point } from '../viewer/view.ts'
import { useEditor, useKeys, useTool } from './context.ts'
import { Handle, Label, Line } from './marks.tsx'
import {
  addSection, deleteCorner, deleteSection, distance, dropCorner, edgesOf, findSnap, moveCorner,
  sectionAt, splitSide, straighten, type NewCorner, type Snap,
} from './outline.ts'
import { PlainEdges, SectionLetter, SectionShape } from './RoofLines.tsx'

const SNAP_PX = 10
/** With Shift the angle matters more, so only a corner right there is joined. */
const SNAP_SHIFT_PX = 3

type Selected = { kind: 'corner' | 'section'; id: string } | null
type Hover = { at: Point; snap: Snap | null; closes: boolean }

const KEYS = [
  ['Enter', 'Close the section'],
  ['Backspace', 'Remove the last corner'],
  ['Shift', 'Keep 45° angles'],
  ['Alt', 'Turn off joining'],
  ['Esc', 'Cancel'],
]
const EDIT_KEYS = [
  ['Arrows', 'Move the chosen corner by 1 pixel, with Shift by 10'],
  ['Delete', 'Remove the chosen corner or section'],
  ['Double-click', 'Add a corner on a side'],
]

function hintOf({ snap, closes }: { snap: Snap | null; closes?: boolean }): string | null {
  if (closes) return 'Closes the section'
  if (!snap) return null
  return snap.kind === 'corner' ? 'Joins this corner' : 'Joins this side'
}

export function DrawStep() {
  const { image, project, store, state, viewer, layer, tools, setMagnify, goTo } = useEditor()
  const { outline, result } = state
  const [drawing, setDrawing] = useState(outline.sections.length === 0)
  const [drawn, setDrawn] = useState<NewCorner[]>([])
  const [hover, setHover] = useState<Hover | null>(null)
  const [selected, setSelected] = useState<Selected>(null)
  const [moving, setMoving] = useState<{ id: string; snap: Snap | null } | null>(null)
  const [said, setSaid] = useState('')
  const edges = useMemo(() => edgesOf(outline), [outline])
  const { scale } = viewer.view

  const inside = (p: Point): Point => ({
    x: Math.min(Math.max(p.x, 0), image.width_px),
    y: Math.min(Math.max(p.y, 0), image.height_px),
  })

  /** Where a click would put the next corner, and what it would join. */
  function aim(raw: Point, mods: ClickMods): Hover {
    let p = inside(raw)
    const last = drawn.at(-1)
    if (mods.shift && last) p = inside(straighten(drawn.at(-2)?.at ?? null, last.at, p))
    const reach = (mods.shift ? SNAP_SHIFT_PX : SNAP_PX) / scale
    const snap = mods.alt ? null : findSnap(outline, p, reach)
    const first = drawn[0]
    if (first && drawn.length >= 3 && distance(p, first.at) <= SNAP_PX / scale) {
      if (snap?.kind !== 'corner' || distance(p, first.at) <= distance(p, snap.at)) {
        return { at: first.at, snap: null, closes: true }
      }
    }
    return { at: snap?.at ?? p, snap, closes: false }
  }

  function close() {
    if (drawn.length < 3) return setSaid('A section needs at least three corners.')
    const { outline: next, id } = addSection(outline, drawn)
    if (id) store.change(() => next)
    setSaid(id ? `Section ${next.sections.at(-1)!.label} is closed.` : 'A section needs three different corners.')
    setDrawn([])
    setHover(null)
  }

  function place(target: Hover) {
    if (target.closes) return close()
    if (drawn.some((c) => distance(c.at, target.at) < 0.5)) return
    setDrawn([...drawn, { at: target.at, snap: target.snap }])
    setSelected(null)
    setSaid(`Corner ${drawn.length + 1} is placed.${target.snap ? ' It joins the drawing.' : ''}`)
  }

  function stopDrawing() {
    setDrawn([])
    setHover(null)
  }

  function choose(tool: 'select' | 'draw') {
    stopDrawing()
    setSelected(null)
    setDrawing(tool === 'draw')
  }

  function remove(what: Selected) {
    if (!what) return
    store.change((o) => (what.kind === 'corner' ? deleteCorner : deleteSection)(o, what.id))
    setSelected(null)
  }

  useTool({
    cursor: drawing ? 'crosshair' : 'default',
    crosshair: drawing,
    onHover: (p, mods) => setHover(p && drawing ? aim(p, mods) : null),
    onClick: (p, mods) => {
      if (!drawing) {
        const section = sectionAt(outline, p)
        return setSelected(section && { kind: 'section', id: section.id })
      }
      const target = aim(p, mods)
      const last = drawn.at(-1)
      // With the keyboard, Enter twice at one place closes the section.
      if (mods.keys && last && distance(last.at, target.at) < 0.5) return close()
      place(target)
    },
    onDoubleClick: (p) => {
      if (drawing) return
      const snap = findSnap(outline, p, SNAP_PX / scale)
      if (snap?.kind !== 'edge') return
      const split = splitSide(outline, snap.at)
      store.change(() => split.outline)
      setSelected({ kind: 'corner', id: split.id })
    },
  })

  useKeys((event) => {
    const undo = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z' && !event.shiftKey
    if (drawn.length > 0 && (event.key === 'Backspace' || undo)) setDrawn(drawn.slice(0, -1))
    else if (event.ctrlKey || event.metaKey || event.altKey) return
    else if (event.key === 'Enter' && drawn.length > 0) close()
    else if (event.key === 'Escape') {
      if (drawn.length > 0) stopDrawing()
      else if (drawing) choose('select')
      else if (selected) setSelected(null)
      else return
    } else if ((event.key === 'Delete' || event.key === 'Backspace') && selected) remove(selected)
    else return
    return true
  })

  // The magnifier follows what is being placed or dragged.
  const movingAt = moving && outline.corners[moving.id]
  const magnified = movingAt ?? (drawing ? hover?.at : null) ?? null
  useEffect(() => setMagnify(magnified), [magnified, setMagnify])
  useEffect(() => () => setMagnify(null), [setMagnify])

  const chosen = (kind: 'corner' | 'section', id: string) =>
    selected?.kind === kind && selected.id === id
  const last = drawn.at(-1)
  const target = moving?.snap ? { at: moving.snap.at, snap: moving.snap } : hover
  const hint = target && hintOf(target)
  const label = outline.sections.length === 0 ? 'A' : null

  return (
    <>
      {tools &&
        createPortal(
          <div className="floating toolbar" role="group" aria-label="Tools">
            <button type="button" aria-label="Select and correct" title="Select and correct" aria-pressed={!drawing} onClick={() => choose('select')}>
              <Icon name="select" />
            </button>
            <button type="button" aria-label="Draw a section" title="Draw a section" aria-pressed={drawing} onClick={() => choose('draw')}>
              <Icon name="section" />
            </button>
          </div>,
          tools,
        )}
      {layer &&
        createPortal(
          <>
            {outline.sections.map((s) => (
              <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} selected={chosen('section', s.id)} />
            ))}
            <PlainEdges
              viewer={viewer} outline={outline} edges={edges} result={result}
              units={project.display_units} labels
            />
            {outline.sections.map((s) => (
              <SectionLetter key={s.id} viewer={viewer} outline={outline} section={s} />
            ))}
            {[...new Set(outline.sections.flatMap((s) => s.corners))].map((id) => (
              <Handle
                key={id}
                viewer={viewer}
                at={outline.corners[id]!}
                name={`Corner ${id.slice(1)}`}
                selected={chosen('corner', id)}
                passive={drawn.length > 0}
                onSelect={() => !drawing && setSelected({ kind: 'corner', id })}
                onPress={() => {
                  if (drawing) place({ at: outline.corners[id]!, snap: { kind: 'corner', id, at: outline.corners[id]! }, closes: false })
                }}
                onMove={(to, mods, how) => {
                  const p = inside(to)
                  if (how === 'keys') return store.change((o) => moveCorner(o, id, p), `keys ${id}`)
                  const snap = mods.alt ? null : findSnap(outline, p, SNAP_PX / scale, id)
                  setMoving({ id, snap })
                  setHover(null)
                  store.change((o) => moveCorner(o, id, snap?.at ?? p), `corner ${id}`)
                }}
                onDrop={() => {
                  if (moving?.snap) {
                    const { snap } = moving
                    store.change((o) => dropCorner(o, id, snap), `corner ${id}`)
                  }
                  store.endMerge()
                  setMoving(null)
                }}
              />
            ))}
            {drawn.slice(1).map((c, i) => (
              <Line key={i} viewer={viewer} a={drawn[i]!.at} b={c.at} className="drawn" />
            ))}
            {last && hover && <Line viewer={viewer} a={last.at} b={hover.at} className="new" />}
            {drawn.map((c, i) => <Dot key={i} at={viewer.toScreen(c.at)} />)}
            {target && hint && (
              <>
                <circle className="snap-ring" cx={viewer.toScreen(target.at).x} cy={viewer.toScreen(target.at).y} r="14" />
                <Label viewer={viewer} at={target.at} text={hint} away={{ x: 0, y: 40 }} className="dark" />
              </>
            )}
          </>,
          layer,
        )}
      <h2>Draw each roof section</h2>
      <p className="soft">
        Click the corners in order. Sections that touch share their corners. Drag any corner later to
        correct it.
      </p>
      <p className="hidden" role="status">
        {said}
      </p>
      <div>
        <h3>Sections</h3>
        <ul className="sections">
          {outline.sections.map((s) => (
            <li key={s.id} className={chosen('section', s.id) ? 'chosen' : ''}>
              <button
                type="button"
                aria-pressed={chosen('section', s.id)}
                onClick={() => {
                  choose('select')
                  setSelected({ kind: 'section', id: s.id })
                }}
              >
                <span className="badge-letter">{s.label}</span>
                {s.corners.length} corners
              </button>
              <button type="button" className="icon-button" aria-label={`Delete section ${s.label}`} title="Delete" onClick={() => remove({ kind: 'section', id: s.id })}>
                <Icon name="trash" />
              </button>
            </li>
          ))}
          {drawn.length > 0 && (
            <li className="chosen">
              <span>Drawing now</span>
              <span className="soft">
                {drawn.length} {drawn.length === 1 ? 'corner' : 'corners'}
              </span>
            </li>
          )}
          {label && drawn.length === 0 && <li className="soft">Nothing is drawn yet.</li>}
        </ul>
      </div>
      <section>
        <h3>{drawing ? 'While drawing' : 'While correcting'}</h3>
        <dl className="keys">
          {(drawing ? KEYS : EDIT_KEYS).map(([key, what]) => (
            <div key={key}>
              <dt>
                <kbd>{key}</kbd>
              </dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
      </section>
      <p className="soft">Lengths are flat until you set the pitch.</p>
      <button
        type="button"
        className="button dark wide"
        disabled={outline.sections.length === 0}
        onClick={() => goTo('pitch')}
      >
        Next, set the pitch
      </button>
    </>
  )
}

function Dot({ at }: { at: Point }) {
  return <circle className="handle-dot" cx={at.x} cy={at.y} r="7" />
}
