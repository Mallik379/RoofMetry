import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { Icon } from '../components/Icon.tsx'
import type { ClickMods } from '../viewer/ImageViewer.tsx'
import type { Point } from '../viewer/view.ts'
import { useEditor, useKeys, useTool } from './context.ts'
import { BackToDraft, BordersAreRight, DRAWING_WARNINGS, FirstEstimate, SourceWarnings } from './FirstEstimate.tsx'
import { Handle, Label, Line } from './marks.tsx'
import { SNAP_PX, useCornerDrag } from './useCornerDrag.ts'
import {
  addSection, deleteCorner, deleteSection, distance, edgesOf, findSnap, sectionAt,
  splitSide, straighten, type NewCorner, type Snap,
} from './outline.ts'
import { RoofGrip } from './RoofGrip.tsx'
import { PlainEdges, SectionLetter, SectionShape, TypedEdges } from './RoofLines.tsx'
import { splitSection } from './whole.ts'

/** With Shift the angle matters more, so only a corner right there is joined. */
const SNAP_SHIFT_PX = 3

type ToolName = 'select' | 'draw' | 'move' | 'split'
type Selected = { kind: 'corner' | 'section'; id: string } | null
type Hover = { at: Point; snap: Snap | null; closes: boolean }

const KEYS = [
  ['Enter', 'Close the section'],
  ['Backspace', 'Remove the last corner'],
  ['Shift', 'Keep 45° angles'],
  ['Alt', 'Turn off joining'],
  ['Esc', 'Cancel'],
]
const MOVE_KEYS = [['Arrows', 'Move the roof by 1 pixel, with Shift by 10'], ['Esc', 'Stop moving']]
const SPLIT_KEYS = [['Enter', 'Set an end of the line at the cross'], ['Esc', 'Cancel']]
const EDIT_KEYS = [
  ['Arrows', 'Move the chosen corner by 1 pixel, with Shift by 10'],
  ['Delete', 'Remove the chosen corner or section'],
  ['Double-click', 'Add a corner on a side'],
]

const HELP = { draw: KEYS, select: EDIT_KEYS, move: MOVE_KEYS, split: SPLIT_KEYS }
const TITLES = { draw: 'While drawing', select: 'While correcting', move: 'While moving', split: 'While splitting' }

function hintOf({ snap, closes }: { snap: Snap | null; closes?: boolean }): string | null {
  if (closes) return 'Closes the section'
  if (!snap) return null
  return snap.kind === 'corner' ? 'Joins this corner' : 'Joins this side'
}

export function DrawStep() {
  const { project, store, state, viewer, layer, tools, setMagnify, goTo } = useEditor()
  const { outline, result } = state
  const [tool, setTool] = useState<ToolName>(outline.sections.length === 0 ? 'draw' : 'select')
  const drawing = tool === 'draw'
  const splitting = tool === 'split'
  const [splitFrom, setSplitFrom] = useState<Snap | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [drawn, setDrawn] = useState<NewCorner[]>([])
  const [hover, setHover] = useState<Hover | null>(null)
  const [selected, setSelected] = useState<Selected>(null)
  const corners = useCornerDrag(() => setHover(null))
  const { moving, inside } = corners
  const [said, setSaid] = useState('')
  const edges = useMemo(() => edgesOf(outline), [outline])
  const { scale } = viewer.view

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

  function choose(next: ToolName) {
    stopDrawing()
    setSelected(null)
    setSplitFrom(null)
    setProblem(null)
    setTool(next)
  }

  /** The place on a border that a click would take as an end of the dividing line. */
  const aimSplit = (raw: Point): Hover | null => {
    const snap = findSnap(outline, inside(raw), SNAP_PX / scale)
    return snap && { at: snap.at, snap, closes: false }
  }

  function placeSplit(p: Point) {
    const end = aimSplit(p)?.snap
    if (!end) return setProblem('Click a place on the border of a section.')
    setProblem(null)
    if (!splitFrom) return setSplitFrom(end)
    const split = splitSection(outline, splitFrom, end)
    setSplitFrom(null)
    if (!split.ok) return setProblem(split.message)
    store.change(() => split.outline)
    choose('select')
    setSaid(`The section is split. The new part is section ${split.label}.`)
  }

  function remove(what: Selected) {
    if (!what) return
    store.change((o) => (what.kind === 'corner' ? deleteCorner : deleteSection)(o, what.id))
    setSelected(null)
  }

  useTool({
    cursor: drawing || splitting ? 'crosshair' : 'default',
    crosshair: drawing || splitting,
    onHover: (p, mods) =>
      setHover(p && (drawing ? aim(p, mods) : splitting ? aimSplit(p) : null)),
    onClick: (p, mods) => {
      if (splitting) return placeSplit(p)
      if (tool === 'move') return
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
      if (tool !== 'select') return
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
      else if (splitFrom) setSplitFrom(null)
      else if (tool !== 'select') choose('select')
      else if (selected) setSelected(null)
      else return
    } else if ((event.key === 'Delete' || event.key === 'Backspace') && selected) remove(selected)
    else return
    return true
  })

  // The magnifier follows what is being placed or dragged.
  const magnified = corners.at ?? (drawing || splitting ? hover?.at : null) ?? null
  useEffect(() => setMagnify(magnified), [magnified, setMagnify])
  useEffect(() => () => setMagnify(null), [setMagnify])

  const chosen = (kind: 'corner' | 'section', id: string) =>
    selected?.kind === kind && selected.id === id
  const last = drawn.at(-1)
  const target = moving?.snap ? { at: moving.snap.at, snap: moving.snap } : hover
  const hint = target && (splitting ? (splitFrom ? 'The line ends here' : 'The line starts here') : hintOf(target))
  const unchecked = outline.draft === 'unchecked'
  const label = outline.sections.length === 0 ? 'A' : null

  return (
    <>
      {tools &&
        createPortal(
          <div className="floating toolbar" role="group" aria-label="Tools">
            <button type="button" aria-label="Select and correct" title="Select and correct" aria-pressed={tool === 'select'} onClick={() => choose('select')}>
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
            {outline.draft ? (
              <TypedEdges viewer={viewer} outline={outline} edges={edges} result={result} units={project.display_units} />
            ) : (
              <PlainEdges
                viewer={viewer} outline={outline} edges={edges} result={result}
                units={project.display_units} labels
              />
            )}
            {outline.sections.map((s) => (
              <SectionLetter key={s.id} viewer={viewer} outline={outline} section={s} />
            ))}
            {corners.ids.map((id) => (
              <Handle
                key={id}
                {...corners.handle(id)}
                selected={chosen('corner', id)}
                passive={drawn.length > 0 || splitting || tool === 'move'}
                onSelect={() => !drawing && setSelected({ kind: 'corner', id })}
                onPress={() => {
                  if (drawing) place({ at: outline.corners[id]!, snap: { kind: 'corner', id, at: outline.corners[id]! }, closes: false })
                }}
              />
            ))}
            {tool === 'move' && <RoofGrip />}
            {splitFrom && hover && <Line viewer={viewer} a={splitFrom.at} b={hover.at} className="new" />}
            {splitFrom && <Dot at={viewer.toScreen(splitFrom.at)} />}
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
      {unchecked ? (
        <>
          <h2>Drawn by the app</h2>
          <p className="soft">
            Check every border against the photo. Drag a corner to correct it. The app never moves it
            back.
          </p>
          <FirstEstimate />
        </>
      ) : (
        <>
          <h2>Draw each roof section</h2>
          <p className="soft">
            Click the corners in order. Sections that touch share their corners. Drag any corner later
            to correct it.
          </p>
        </>
      )}
      <SourceWarnings codes={DRAWING_WARNINGS} />
      {unchecked && !project.location?.heights && (
        <p className="advice">
          The roof heights are not known here, so the app drew only the outline of the building. Split
          it along its ridges, hips and valleys.
        </p>
      )}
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
      {outline.sections.length > 0 && (
        <div className="buttons">
          <button type="button" className="button plain" aria-pressed={tool === 'move'} onClick={() => choose(tool === 'move' ? 'select' : 'move')}>
            <Icon name="move" />
            Move the roof
          </button>
          <button type="button" className="button plain" aria-pressed={splitting} onClick={() => choose(splitting ? 'select' : 'split')}>
            <Icon name="split" />
            Split a section
          </button>
        </div>
      )}
      {tool === 'move' && <p role="status">Drag the roof, or use the arrow keys.</p>}
      {splitting && (
        <p role="status">
          {splitFrom ? 'Now click the other end of the line.' : 'Click two places on the border of a section. The line between them divides it.'}
        </p>
      )}
      {problem && <p className="advice warning" role="alert">{problem}</p>}
      <section>
        <h3>{TITLES[tool]}</h3>
        <dl className="keys">
          {HELP[tool].map(([key, what]) => (
            <div key={key}>
              <dt>
                <kbd>{key}</kbd>
              </dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
      </section>
      {outline.sections.some((s) => s.pitch12 === null) && (
        <p className="soft">Lengths are flat until you set the pitch.</p>
      )}
      {unchecked ? (
        <BordersAreRight />
      ) : (
        <button
          type="button"
          className="button dark wide"
          disabled={outline.sections.length === 0}
          onClick={() => goTo('pitch')}
        >
          Next, set the pitch
        </button>
      )}
      {outline.draft && <BackToDraft />}
    </>
  )
}

function Dot({ at }: { at: Point }) {
  return <circle className="handle-dot" cx={at.x} cy={at.y} r="7" />
}
