import { useState } from 'react'
import { ApiError } from '../api/client.ts'
import { deleteProject } from '../api/projects.ts'
import { asApiError } from '../api/useLoad.ts'
import { Dialog } from '../components/Dialog.tsx'
import { FormError } from '../components/Field.tsx'

interface Props {
  project: { id: string; name: string }
  onDeleted: () => void
  onKeep: () => void
}

export function DeleteDialog({ project, onDeleted, onKeep }: Props) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      await deleteProject(project.id)
    } catch (caught) {
      // Somebody else was faster: it is gone, as wanted.
      if (!(caught instanceof ApiError && caught.status === 404)) {
        setError(asApiError(caught).message)
        setBusy(false)
        return
      }
    }
    onDeleted()
  }

  return (
    <Dialog title={`Delete “${project.name}”?`} onCancel={busy ? undefined : onKeep}>
      <p>The photo or drawing, the drawn roof and all its measurements are deleted for good.</p>
      <FormError message={error} />
      <div className="buttons">
        <button type="button" className="button danger" disabled={busy} onClick={() => void remove()}>
          Delete project
        </button>
        <button type="button" className="button plain" disabled={busy} data-first-focus onClick={onKeep}>
          Keep it
        </button>
      </div>
    </Dialog>
  )
}
