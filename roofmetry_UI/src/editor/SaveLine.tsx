import { useState } from 'react'
import { asApiError } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { FormError } from '../components/Field.tsx'
import type { EditorStore, SaveState } from './store.ts'

const WORDS: Record<SaveState, string> = {
  saved: 'Saved',
  waiting: 'Saving',
  saving: 'Saving',
  retrying: 'Not saved, trying again',
  conflict: 'Not saved',
  refused: 'Not saved',
}

/** Says whether the drawing is saved, and asks when it was changed in another tab. */
export function SaveLine({ store, save, message }: {
  store: EditorStore
  save: SaveState
  message: string | null
}) {
  const [later, setLater] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function load() {
    setBusy(true)
    setError(null)
    try {
      await store.loadNewer()
      setLater(false)
    } catch (caught) {
      setError(asApiError(caught).message)
    }
    setBusy(false)
  }

  return (
    <>
      <p className={save === 'saved' ? 'save-line' : 'save-line busy'} role="status">
        {WORDS[save]}
        {save === 'refused' && message && `: ${message}`}
      </p>
      {save === 'conflict' && later && (
        <button type="button" className="button" onClick={() => setLater(false)}>
          Load the newer version
        </button>
      )}
      {save === 'conflict' && !later && (
        <Dialog title="This project changed in another tab" onCancel={() => setLater(true)}>
          <p>
            To avoid overwriting that work, your last change was not saved. Load the newer version to
            continue.
          </p>
          <FormError message={error} />
          <div className="buttons">
            <button type="button" className="button dark" disabled={busy} onClick={() => void load()}>
              Load the newer version
            </button>
            <button type="button" className="button plain" onClick={() => setLater(true)}>
              Not now
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}
