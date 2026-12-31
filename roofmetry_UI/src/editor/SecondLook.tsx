import { useCallback, useState } from 'react'
import { createPortal } from 'react-dom'
import { askSecondLook, getSecondLooks, noteDecision, type SecondLooks } from '../api/secondLook.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { useAuth } from '../auth/AuthProvider.tsx'
import { Dialog } from '../components/Dialog.tsx'
import { FormError } from '../components/Field.tsx'
import { useEditor } from './context.ts'
import { Label, Line, middle } from './marks.tsx'
import type { Edge } from './outline.ts'
import { doubtsFor, putOnLine, type OpenDoubt } from './suggestions.ts'

interface Props {
  edges: readonly Edge[]
  nameOf: (edge: Edge) => string
}

/** An AI service compares the borders with the photo. It is only there when the server has
 * one, and it only suggests: the drawing changes with "Use it" and with nothing else. */
export function SecondLook(props: Props) {
  const { project } = useEditor()
  const looks = useLoad(useCallback((s: AbortSignal) => getSecondLooks(project.id, s), [project.id]))
  if (!looks.data?.service) return null
  return <Looking {...props} service={looks.data.service} looks={looks.data} reload={looks.reload} />
}

function agreed(key: string): boolean {
  try {
    return localStorage.getItem(key) === 'yes'
  } catch {
    return false // The browser keeps nothing: ask each time.
  }
}

function Looking({ edges, nameOf, service, looks, reload }: Props & { service: string; looks: SecondLooks; reload: () => void }) {
  const { project, store, state, viewer, layer } = useEditor()
  const auth = useAuth().state
  const [warning, setWarning] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [shown, setShown] = useState<string | null>(null)
  // Each person agrees for themselves, and again when the service is another one.
  const consent = `second look ${service} ${auth.kind === 'in' ? auth.me.user.id : ''}`
  const newest = looks.looks[0]
  const doubts = newest ? doubtsFor(newest.borders, edges) : []
  const open = doubts.filter((d) => !d.settled)
  const suggestion = open.find((d) => d.edge_key === shown)

  async function ask() {
    setWarning(false)
    setBusy(true)
    setError(null)
    setShown(null)
    try {
      await store.saveNow() // the service gets the drawing as the server has it
      if (store.unsaved) throw new Error('unsaved')
      await askSecondLook(project.id, store.get().revision)
      reload()
    } catch (caught) {
      setError(store.unsaved ? 'Your drawing is not saved yet. Wait until it is, then ask again.' : asApiError(caught).message)
      reload() // the number left for today may have changed
    } finally {
      setBusy(false)
    }
  }

  async function decide(doubt: OpenDoubt, decision: 'used' | 'kept') {
    setError(null)
    setShown(null)
    if (decision === 'used') store.change((o) => putOnLine(o, doubt.edge, doubt.line!))
    try {
      await noteDecision(project.id, newest!.id, doubt.edge_key, decision)
      reload()
    } catch (caught) {
      setError(asApiError(caught).message)
    }
  }

  return (
    <section aria-label="Second look" className="second-look">
      {layer && createPortal(
        <>
          {suggestion?.line && (
            <>
              <Line viewer={viewer} a={suggestion.line.a} b={suggestion.line.b} className="suggested" />
              <Label viewer={viewer} at={middle(suggestion.line.b, middle(suggestion.line.a, suggestion.line.b))} text="Suggested" away={{ x: 0, y: -24 }} />
            </>
          )}
          {open.map((d) => {
            // Not in the middle: there the edge has its own label.
            const p = viewer.toScreen({ x: d.edge.a.x * 0.8 + d.edge.b.x * 0.2, y: d.edge.a.y * 0.8 + d.edge.b.y * 0.2 })
            return (
              <g key={d.edge_key} className="doubt" transform={`translate(${p.x} ${p.y})`} role="img" aria-label={`Doubt ${d.number}: ${d.reason}`}>
                <title>{d.reason}</title>
                <circle r="13" />
                <text textAnchor="middle" dominantBaseline="central">{d.number}</text>
              </g>
            )
          })}
        </>,
        layer,
      )}
      <h3>Second look</h3>
      {!newest && <p>An AI service can compare your borders with the photo. It only suggests, and you decide.</p>}
      {newest && (
        <>
          <p role="status">
            {doubts.length === 0
              ? `${newest.service} has no doubts about your borders.`
              : open.length === 0 ? 'You decided about every doubt.'
                : `${newest.service} doubts ${open.length} ${open.length === 1 ? 'border' : 'borders'}. It can be wrong, so you decide.`}
          </p>
          {newest.revision !== state.revision && <p className="soft">The drawing has changed since it looked.</p>}
        </>
      )}
      {open.length > 0 && (
        <ol className="doubts">
          {open.map((d) => (
            <li key={d.edge_key} value={d.number}>
              <h4><span className="doubt-number">{d.number}</span> {nameOf(d.edge)}</h4>
              <p>{d.reason}</p>
              {!d.line && <p className="soft">It suggests no other line.</p>}
              <div className="buttons">
                {d.line && (
                  <>
                    <button
                      type="button" className="button plain"
                      onClick={() => {
                        setShown(shown === d.edge_key ? null : d.edge_key)
                        if (shown !== d.edge_key) viewer.show([d.edge.a, d.edge.b, d.line!.a, d.line!.b])
                      }}
                    >
                      {shown === d.edge_key ? 'Hide' : 'Show'} suggestion
                    </button>
                    <button type="button" className="button dark" onClick={() => void decide(d, 'used')}>Use it</button>
                  </>
                )}
                <button type="button" className="button plain" onClick={() => void decide(d, 'kept')}>Keep mine</button>
              </div>
            </li>
          ))}
        </ol>
      )}
      <FormError message={error} />
      {busy ? <p role="status">{service} is looking. This can take a minute. You can go on working.</p> : (
        <button
          type="button" className="button plain" disabled={looks.left_today === 0}
          onClick={() => (agreed(consent) ? void ask() : setWarning(true))}
        >
          {newest ? 'Ask again' : 'Ask for a second look'}
        </button>
      )}
      <p className="soft">
        {looks.left_today === 0 ? 'Your company used all looks for today.' : `${looks.left_today} left today for your company.`} A suggestion never moves a corner by itself.
      </p>
      {warning && (
        <Dialog title={`Send the photo to ${service}?`} onCancel={() => setWarning(false)}>
          <p>The part of the photo with the roof and your lines go to {service}, a service outside this app.</p>
          <p>The address, names and the file name are not sent. This is asked once.</p>
          <div className="buttons">
            <button
              type="button" className="button dark"
              onClick={() => {
                try {
                  localStorage.setItem(consent, 'yes')
                } catch {
                  // Then it is asked again next time.
                }
                void ask()
              }}
            >
              Send it
            </button>
            <button type="button" className="button plain" data-first-focus onClick={() => setWarning(false)}>Do not send</button>
          </div>
        </Dialog>
      )}
    </section>
  )
}
