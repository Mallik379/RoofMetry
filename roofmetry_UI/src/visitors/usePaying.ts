import { useEffect, useState } from 'react'

const HOUR = 3_600_000
const LATE = 120_000

/** Coming back from the payment page proves nothing: the money is there when the provider
 * says so, seconds later. This remembers that somebody went to pay, and asks again until
 * `waiting` ends. `id` says for what. */
export function usePaying(id: string, waiting: boolean, ask: () => void) {
  const key = `paying ${id}`
  const [since, setSince] = useState(() => {
    const at = Number(sessionStorage.getItem(key))
    return at > Date.now() - HOUR ? at : null
  })
  const [late, setLate] = useState(false)
  const paying = since !== null && waiting

  useEffect(() => {
    if (!paying) return
    const again = setInterval(ask, 3000)
    const slow = setTimeout(() => setLate(true), LATE)
    return () => {
      clearInterval(again)
      clearTimeout(slow)
    }
  }, [paying, ask])

  // The back button can show this page as it was left, with its button still busy.
  useEffect(() => {
    const shown = (event: PageTransitionEvent) => {
      if (event.persisted) location.reload()
    }
    addEventListener('pageshow', shown)
    return () => removeEventListener('pageshow', shown)
  }, [])

  // Said once: the next visit to this page is an ordinary one.
  const arrived = since !== null && !waiting
  useEffect(() => {
    if (arrived) sessionStorage.removeItem(key)
  }, [arrived, key])

  return {
    paying,
    /** The provider has confirmed what they went to pay. */
    arrived,
    /** It takes longer than usual. */
    late: paying && late,
    go(url: string) {
      sessionStorage.setItem(key, String(Date.now()))
      location.assign(url)
    },
    /** They came back without paying. */
    stop() {
      sessionStorage.removeItem(key)
      setSince(null)
      setLate(false)
    },
  }
}
