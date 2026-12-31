import { useState } from 'react'
import { createPortal } from 'react-dom'
import type { FoundFace, Proposals } from '../api/proposals.ts'
import { useEditor, useTool } from '../editor/context.ts'
import { Label } from '../editor/marks.tsx'
import { contains, middleOf } from '../editor/outline.ts'
import { labelWidth, SectionShape } from '../editor/RoofLines.tsx'
import { addFaces, pitchWords, pointsOfFace, scaleWords, sectionOver, takeScale } from './found.ts'

const pitchOf = (f: FoundFace) => (f.pitch12 === null ? '' : `, ${f.pitch12}/12`)

/** Scale and faces read from the lines of a drawing. Each one waits for a person. */
export function FoundInDrawing({ found, onLeave }: {
  found: Proposals
  /** To the ordinary way: two known lengths, and drawing by hand. */
  onLeave: () => void
}) {
  const { store, state, viewer, layer, goTo } = useEditor()
  const { outline } = state
  const [others, setOthers] = useState(false)
  const [at, setAt] = useState<string | null>(null)
  const [said, setSaid] = useState('')
  const all = found.faces.map((face, i) => {
    const points = pointsOfFace(found, face)
    return { face, points, name: `Face ${i + 1}`, over: sectionOver(outline, points) }
  })
  const roof = all.filter((f) => f.face.group === 1)
  const shown = others ? all : roof
  const waiting = roof.filter((f) => !f.over)
  const hidden = all.length - roof.length
  const scaled = outline.references.length >= 2
  const { scale } = found
  const doubtful = found.warnings.length > 0

  function add(faces: FoundFace[]) {
    const next = addFaces(outline, found, faces)
    const count = next.sections.length - outline.sections.length
    if (count === 0) return
    store.change(() => next)
    setSaid(count === 1 ? `Added as section ${next.sections.at(-1)!.label}.` : `${count} faces are added.`)
  }

  useTool({
    cursor: 'pointer',
    crosshair: true,
    onHover: (p) => setAt((p && shown.find((f) => contains(f.points, p))?.face.id) ?? null),
    onClick: (p) => {
      const hit = shown.find((f) => contains(f.points, p))
      if (hit && !hit.over) add([hit.face])
    },
  })

  return (
    <>
      {layer &&
        createPortal(
          <>
            {outline.sections.map((s) => (
              <SectionShape key={s.id} viewer={viewer} outline={outline} section={s} />
            ))}
            {[...shown].sort((a, b) => Number(b.over !== null) - Number(a.over !== null)).map(({ face, points, over }) => {
              const screen = points.map(viewer.toScreen)
              const text = over ? `Added as ${over.label}${pitchOf(face)}` : `Click to add${pitchOf(face)}`
              const xs = screen.map((p) => p.x)
              // On a small face the words would cover its neighbours.
              const fits = Math.max(...xs) - Math.min(...xs) > labelWidth(text) || at === face.id
              return (
                <g key={face.id}>
                  <polygon
                    className={over ? 'found-face added' : at === face.id ? 'found-face on' : 'found-face'}
                    points={screen.map((p) => `${p.x},${p.y}`).join(' ')}
                  />
                  {fits && <Label viewer={viewer} at={middleOf(points)} text={text} className={over ? 'dark' : ''} />}
                </g>
              )
            })}
          </>,
          layer,
        )}
      <h2>{roof.length > 0 ? 'We found the roof in your drawing' : 'We found a scale in your drawing'}</h2>
      <p className="soft">Nothing counts until you add it. You can also ignore this and draw by hand.</p>
      {scale && !scaled && (
        <section className="found-scale" aria-label="Scale found">
          <h3>Is this the scale?</h3>
          <p>{scaleWords(found)}</p>
          {found.warnings.map((w) => <p key={w.code} className="strong" role="alert">{w.message}</p>)}
          <div className="buttons">
            <button type="button" className={doubtful ? 'button plain' : 'button dark'} onClick={() => store.change((o) => takeScale(o, scale))}>
              {doubtful ? 'Use it anyway' : 'Yes, use it'}
            </button>
            <button type="button" className={doubtful ? 'button dark' : 'button plain'} onClick={onLeave}>No, set it myself</button>
          </div>
        </section>
      )}
      {scaled && <p className="advice good" role="status">The scale is set.</p>}
      {!scale && !scaled && (
        <p className="advice">No scale was found on the drawing. You set it yourself with two lengths you know.</p>
      )}
      <p className="hidden" role="status">{said}</p>
      {roof.length > 0 && (
        <section>
          <h3>Faces</h3>
          <table className="numbers">
            <tbody>
              <tr><th scope="row">Added</th><td className="strong">{roof.length - waiting.length}</td></tr>
              <tr><th scope="row">Waiting</th><td className="strong">{waiting.length}</td></tr>
            </tbody>
          </table>
          {waiting.length > 0 && (
            <button type="button" className="button plain" onClick={() => add(roof.map((f) => f.face))}>
              {waiting.length === roof.length ? `Add all ${roof.length} faces` : `Add the other ${waiting.length}`}
            </button>
          )}
          <ul className="sections found-list">
            {shown.map(({ face, name, over }) => (
              <li key={face.id} className={at === face.id ? 'chosen' : ''}>
                <button
                  type="button" aria-disabled={over !== null}
                  onFocus={() => setAt(face.id)} onBlur={() => setAt(null)}
                  onClick={() => !over && add([face])}
                >
                  {over ? `${name}, added as ${over.label}` : `Add ${name.toLowerCase()}`}{pitchOf(face)}
                </button>
              </li>
            ))}
          </ul>
          {hidden > 0 && (
            <button type="button" className="link" aria-pressed={others} onClick={() => setOthers(!others)}>
              {others ? 'Hide' : 'Show'} {hidden === 1 ? '1 other shape' : `${hidden} other shapes`} on the sheet
            </button>
          )}
          <h3>Pitch</h3>
          <p>{pitchWords(roof.map((f) => f.face))}</p>
        </section>
      )}
      <button type="button" className="button dark wide" onClick={() => (scaled ? goTo('draw') : onLeave())}>
        {!scaled ? 'Next, set the scale' : outline.sections.length > 0 ? 'Next, check the drawing' : 'Next, draw the roof'}
      </button>
    </>
  )
}
