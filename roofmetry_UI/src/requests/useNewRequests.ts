import { useCallback, useEffect } from 'react'
import { useLocation } from 'react-router'
import { listRequests } from '../api/requests.ts'
import { useLoad } from '../api/useLoad.ts'

const ASK_EVERY_MS = 60_000

/** How many requests are new, for the menu. Null while it is not known. */
export function useNewRequests(wanted: boolean): number | null {
  const { data, reload } = useLoad(
    useCallback(
      async (signal: AbortSignal) => (wanted ? (await listRequests('new', 0, 1, signal)).counts.new : null),
      [wanted],
    ),
  )
  const { key } = useLocation()
  // Also after leaving a page, because starting or erasing one changes the number.
  useEffect(() => reload(), [key, reload])
  useEffect(() => {
    const timer = setInterval(() => document.visibilityState === 'visible' && reload(), ASK_EVERY_MS)
    return () => clearInterval(timer)
  }, [reload])
  return data
}
