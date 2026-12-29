/** What the Draw step says about a drawing that the app made. */
import { useState } from 'react'
import { goBackToDraft } from '../api/projects.ts'
import { asApiError } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { Icon } from '../components/Icon.tsx'
import { useEditor } from './context.ts'
import { DATE_ISSUES, textOf, whyMissing } from './issues.ts'
import { BigArea } from './Numbers.tsx'
import { hasDirection } from './slopes.ts'
import { versionOf } from './useStore.ts'

/** The measured area, plainly marked as not checked. */
export function FirstEstimate() {
  const { project, state } = useEditor()
  const { outline, result, save } = state
  const area = result?.totals.area_m2
  return (
    <div className={save === 'saved' ? 'estimate' : 'estimate outdated'}>
      <p className="strong">First estimate, not checked yet</p>
      {area == null ? (
        <p>Not available yet. {whyMissing(area, true, outline, result)}</p>
      ) : (
        <BigArea m2={area} units={project.display_units} />
      )}
    </div>
  )
}

/** Photo and heights of different years, or an outline that may lie beside the roof. */
export function SourceWarnings({ codes }: { codes: string[] }) {
  const { state } = useEditor()
  const issues = state.result?.issues.filter((i) => codes.includes(i.code)) ?? []
  return issues.map((i) => (
    <p key={i.code} className="advice warning">
      {textOf(i, state.outline, state.result)}
    </p>
  ))
}
export const DRAWING_WARNINGS = [...DATE_ISSUES, 'building_not_aligned']

export function BordersAreRight() {
  const { store, state, goTo } = useEditor()
  const { sections } = state.outline
  return (
    <button
      type="button"
      className="button dark wide"
      disabled={sections.length === 0}
      onClick={() => {
        store.change((o) => ({ ...o, draft: 'checked' }))
        goTo(sections.every((s) => s.pitch12 !== null && hasDirection(s)) ? 'check' : 'pitch')
      }}
    >
      <Icon name="check" />
      The borders are right
    </button>
  )
}

export function BackToDraft() {
  const { project, store } = useEditor()
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function back() {
    setBusy(true)
    setError(null)
    try {
      const made = await store.act((revision) => goBackToDraft(project.id, revision))
      if (made) store.replace(versionOf(made))
    } catch (caught) {
      setError(asApiError(caught).message)
    } finally {
      setBusy(false)
      setAsking(false)
    }
  }
  return (
    <>
      <button type="button" className="link" onClick={() => setAsking(true)}>
        Go back to the automatic drawing
      </button>
      {error && <p className="advice blocker" role="alert">{error}</p>}
      {asking && (
        <Dialog title="Go back to the automatic drawing?" onCancel={busy ? undefined : () => setAsking(false)}>
          <p>
            It replaces everything you changed: corners, pitches and decisions about edges. This
            cannot be undone. Confirmed versions stay as they are.
          </p>
          <div className="buttons">
            <button type="button" className="button danger" disabled={busy} onClick={() => void back()}>
              Replace my changes
            </button>
            <button type="button" className="button plain" disabled={busy} data-first-focus onClick={() => setAsking(false)}>
              Keep my changes
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}
