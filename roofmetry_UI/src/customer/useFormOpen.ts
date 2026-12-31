import { useCallback } from 'react'
import { ApiError } from '../api/client.ts'
import { myForm } from '../api/customers.ts'
import { useLoad } from '../api/useLoad.ts'

/** Does the company take requests now? Null while it is not known. */
export function useFormOpen(wanted = true): boolean | null {
  const { data } = useLoad(
    useCallback(
      async (signal: AbortSignal) => {
        if (!wanted) return null
        try {
          await myForm(signal)
          return true
        } catch (error) {
          if (error instanceof ApiError && error.code === 'form_closed') return false
          throw error
        }
      },
      [wanted],
    ),
  )
  return data
}
