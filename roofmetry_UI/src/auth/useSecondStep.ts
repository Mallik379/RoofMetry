import { useState } from 'react'
import { ApiError } from '../api/client.ts'
import { asApiError } from '../api/useLoad.ts'

/** Sends a password, and asks for the code of the second step only when the account has one.
 * `send` runs first without a code and then again with it. */
export function useSecondStep(send: (code?: string) => Promise<void>) {
  const [asked, setAsked] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function submit(code?: string) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await send(code)
    } catch (caught) {
      const { code: kind, message } = asApiError(caught)
      if (kind === 'code_needed') setAsked(true)
      else {
        setError(message)
        // Only the code can be put right here; everything else on the form before.
        if (kind !== 'wrong_code' && !(caught instanceof ApiError && caught.unreachable)) setAsked(false)
      }
    } finally {
      setBusy(false)
    }
  }
  function back() {
    setAsked(false)
    setError(null)
  }
  return { asked, busy, error, submit, back }
}
