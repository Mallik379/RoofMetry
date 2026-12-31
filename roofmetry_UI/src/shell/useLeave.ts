import { useState } from 'react'
import { asApiError } from '../api/useLoad.ts'
import { saveAll } from '../editor/openStores.ts'

/** Before the open drawings are given up, for signing out or changing the company: save
 * them first. When that fails, a second click gives them up. */
export function useLeave() {
  const [problem, setProblem] = useState<string | null>(null)
  const [unsaved, setUnsaved] = useState(false)

  async function leave(go: () => Promise<void>) {
    setProblem(null)
    if (!unsaved && !(await saveAll())) {
      setUnsaved(true)
      setProblem('Some changes are not saved yet. Click again to give them up.')
      return
    }
    setUnsaved(false)
    await go().catch((error: unknown) => setProblem(asApiError(error).message))
  }
  return { leave, problem }
}
