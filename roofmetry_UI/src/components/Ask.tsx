import { useState } from 'react'
import { ApiError } from '../api/client.ts'
import { asApiError } from '../api/useLoad.ts'
import { Dialog } from './Dialog.tsx'
import { FormError } from './Field.tsx'

/** A question before something changes. When it is gone already, that is fine too. */
export function Ask({ title, words, yes, no = 'Keep it', danger, act, onDone, onNo }: {
  title: string
  words: React.ReactNode
  yes: string
  no?: string
  danger?: boolean
  act: () => Promise<unknown>
  onDone: () => void
  onNo: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function go() {
    setBusy(true)
    setError(null)
    try {
      await act()
    } catch (caught) {
      if (!(caught instanceof ApiError && caught.status === 404)) {
        setError(asApiError(caught).message)
        return setBusy(false)
      }
    }
    onDone()
  }
  return (
    <Dialog title={title} onCancel={busy ? undefined : onNo}>
      {typeof words === 'string' ? <p>{words}</p> : words}
      <FormError message={error} />
      <div className="buttons">
        <button type="button" className={danger ? 'button danger' : 'button dark'} disabled={busy} onClick={() => void go()}>{yes}</button>
        <button type="button" className="button plain" disabled={busy} data-first-focus onClick={onNo}>{no}</button>
      </div>
    </Dialog>
  )
}
