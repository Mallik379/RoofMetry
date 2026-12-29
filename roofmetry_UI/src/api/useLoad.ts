import { useCallback, useEffect, useState } from 'react'
import { ApiError } from './client.ts'

export interface Load<T> {
  data: T | null
  error: ApiError | null
  loading: boolean
  reload: () => void
}

export function asApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error
  return new ApiError(0, 'unexpected', 'Something went wrong. Please try again.')
}

/** Loads something when a screen opens. `load` must be stable (module level or useCallback).
 * While loading again, the last data stays. */
export function useLoad<T>(load: (signal: AbortSignal) => Promise<T>): Load<T> {
  const [state, setState] = useState<Omit<Load<T>, 'reload'>>({
    data: null,
    error: null,
    loading: true,
  })
  const [round, setRound] = useState(0)
  useEffect(() => {
    const stop = new AbortController()
    setState((s) => ({ ...s, loading: true }))
    load(stop.signal).then(
      (data) => {
        if (!stop.signal.aborted) setState({ data, error: null, loading: false })
      },
      (error: unknown) => {
        if (!stop.signal.aborted) {
          setState((s) => ({ ...s, error: asApiError(error), loading: false }))
        }
      },
    )
    return () => stop.abort()
  }, [load, round])
  const reload = useCallback(() => setRound((n) => n + 1), [])
  return { ...state, reload }
}
