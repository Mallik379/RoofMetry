import { useCallback, useEffect, useRef, useState } from 'react'
import {
  getTakeoff, putTakeoff, type ProductId, type Products, type Takeoff,
} from '../api/takeoffs.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'

const WAIT_MS = 350

/** What is still on its way to the server when a tab closes. Opening it again waits for it,
 * or the tab would begin with the options from before. */
const sending = new Map<string, Promise<unknown>>()

export interface TakeoffState<P extends ProductId> {
  /** The last answer of the server; null before the first calculation. */
  takeoff: Takeoff<P> | null
  /** What the person sees and changes; the server may still be working on it. */
  options: Products[P]['options'] | null
  loading: boolean
  loadError: string | null
  reload: () => void
  busy: boolean
  problem: string | null
  start: () => void
  change: (options: Partial<Products[P]['options']>) => void
}

/** The options of one product and what the server works out from them. */
export function useTakeoff<P extends ProductId>(project: string, product: P): TakeoffState<P> {
  type Options = Products[P]['options']
  const place = `${project}/${product}`
  const list = useLoad(
    useCallback(
      async (signal: AbortSignal) => {
        await sending.get(place)
        return { found: await getTakeoff(project, product, signal) }
      },
      [project, product, place],
    ),
  )
  const [answer, setAnswer] = useState<Takeoff<P> | null>(null)
  const [mine, setMine] = useState<Options | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const wanted = useRef<Partial<Options> | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const running = useRef(false)

  const send = useCallback(() => {
    window.clearTimeout(timer.current)
    if (running.current || !wanted.current) return
    running.current = true
    const work = async () => {
      // One at a time and always the newest, so that an old answer never comes last.
      while (wanted.current) {
        const options = wanted.current
        wanted.current = null
        try {
          const made = await putTakeoff(project, product, options)
          if (wanted.current) continue
          setAnswer(made)
          setMine(made.options)
          setProblem(null)
        } catch (error) {
          if (!wanted.current) setProblem(asApiError(error).message)
        }
      }
      running.current = false
      sending.delete(place)
      setBusy(false)
    }
    sending.set(place, work())
  }, [project, product, place])

  useEffect(() => send, [send])

  const takeoff = answer ?? list.data?.found ?? null
  const options = mine ?? takeoff?.options ?? null
  const latest = useRef(options)
  latest.current = options

  return {
    takeoff,
    options,
    loading: list.loading && !list.data,
    loadError: list.error?.message ?? null,
    reload: list.reload,
    busy,
    problem,
    start: () => {
      wanted.current = {}
      setBusy(true)
      send()
    },
    change: (some) => {
      if (!latest.current) return
      const next = { ...latest.current, ...some }
      latest.current = next
      wanted.current = next
      setMine(next)
      setBusy(true)
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(send, WAIT_MS)
    },
  }
}
