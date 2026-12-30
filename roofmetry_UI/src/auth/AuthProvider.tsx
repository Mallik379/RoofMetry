import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { ApiError, onSessionEnded } from '../api/client.ts'
import { asApiError } from '../api/useLoad.ts'
import { forgetAll } from '../editor/openStores.ts'
import {
  getMe,
  signOut as sendSignOut,
  signOutEverywhere as sendSignOutEverywhere,
  type Me,
} from './api.ts'
import { SignInAgainDialog } from './SignInAgainDialog.tsx'

type State =
  | { kind: 'loading' }
  | { kind: 'problem'; error: ApiError }
  | { kind: 'out' }
  | { kind: 'in'; me: Me }

interface Auth {
  state: State
  retry: () => void
  signedIn: (me: Me) => void
  signOut: (everywhere?: boolean) => Promise<void>
  /** The person works in another of their companies now. Open drawings are given up. */
  switched: (me: Me) => void
}

/** The sign-in belongs to the browser, so its other tabs follow a change of the company. */
const CHANNEL = 'company'

const AuthContext = createContext<Auth | null>(null)

export function useAuth(): Auth {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth needs an AuthProvider')
  return auth
}

interface Waiting {
  go: () => void
  giveUp: (error: unknown) => void
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [ended, setEnded] = useState(false)
  const [round, setRound] = useState(0)
  const waiting = useRef(new Set<Waiting>())
  const tabs = useRef<BroadcastChannel | null>(null)

  useEffect(() => {
    const stop = new AbortController()
    getMe(stop.signal).then(
      (me) => !stop.signal.aborted && setState({ kind: 'in', me }),
      (caught: unknown) => {
        if (stop.signal.aborted) return
        const error = asApiError(caught)
        setState(error.code === 'not_signed_in' ? { kind: 'out' } : { kind: 'problem', error })
      },
    )
    return () => stop.abort()
  }, [round])

  const isIn = state.kind === 'in'
  useEffect(() => {
    if (!isIn) return
    onSessionEnded((signal) => {
      setEnded(true)
      return new Promise<void>((resolve, reject) => {
        const one: Waiting = { go: resolve, giveUp: reject }
        waiting.current.add(one)
        signal?.addEventListener('abort', () => {
          waiting.current.delete(one)
          reject(signal.reason)
        })
      })
    })
    return () => onSessionEnded(null)
  }, [isIn])

  const signedIn = useCallback((me: Me) => {
    setState({ kind: 'in', me })
    setEnded(false)
    for (const one of waiting.current) one.go()
    waiting.current.clear()
  }, [])

  const leave = useCallback(() => {
    forgetAll()
    setState({ kind: 'out' })
    setEnded(false)
    for (const one of waiting.current) {
      one.giveUp(new ApiError(401, 'not_signed_in', 'Sign in first.'))
    }
    waiting.current.clear()
  }, [])

  const switched = useCallback((me: Me) => {
    forgetAll()
    setState({ kind: 'in', me })
    // On the channel this tab listens on: a channel does not hear its own messages.
    tabs.current?.postMessage(me.company.id)
  }, [])

  const company = state.kind === 'in' ? state.me.company.id : null
  useEffect(() => {
    const channel = new BroadcastChannel(CHANNEL)
    tabs.current = channel
    channel.onmessage = (event) => {
      if (company !== null && event.data !== company) window.location.assign('/')
    }
    return () => channel.close()
  }, [company])

  const signOut = useCallback(async (everywhere = false) => {
    try {
      await (everywhere ? sendSignOutEverywhere() : sendSignOut())
    } catch (error) {
      if (!(error instanceof ApiError && error.code === 'not_signed_in')) throw error
    }
    leave()
  }, [leave])

  const retry = useCallback(() => {
    setState({ kind: 'loading' })
    setRound((n) => n + 1)
  }, [])

  const auth = useMemo(
    () => ({ state, retry, signedIn, signOut, switched }),
    [state, retry, signedIn, signOut, switched],
  )
  return (
    <AuthContext value={auth}>
      {children}
      {ended && state.kind === 'in' && (
        <SignInAgainDialog before={state.me} onSignedIn={signedIn} onLeave={leave} />
      )}
    </AuthContext>
  )
}
