/** The one way the UI talks to the backend. Every failure becomes an ApiError. */

export class ApiError extends Error {
  constructor(
    /** HTTP status, or 0 when no answer came at all. */
    readonly status: number,
    readonly code: string,
    message: string,
    /** Extra facts the server sent, such as `blockers` or `retry_after_s`. */
    readonly details: Record<string, unknown> = {},
  ) {
    super(message)
    this.name = 'ApiError'
  }

  /** The server or its database cannot be reached; trying again later may help. */
  get unreachable(): boolean {
    return this.code === 'server_unreachable' || this.code === 'database_down'
  }
}

export function unreachable(): ApiError {
  return new ApiError(
    0,
    'server_unreachable',
    'The server is not answering. Check your internet connection, then try again.',
  )
}

/** Turns an answer that is not a success into an ApiError. */
export function errorFrom(status: number, body: string): ApiError {
  try {
    const parsed: unknown = JSON.parse(body)
    if (parsed && typeof parsed === 'object') {
      const { code, message, ...details } = parsed as Record<string, unknown>
      if (typeof code === 'string' && typeof message === 'string') {
        return new ApiError(status, code, message, details)
      }
    }
  } catch {
    // Not from our backend: see below.
  }
  // Our backend always answers {code, message}. A 5xx without it comes from the proxy
  // in front, which could not reach the backend.
  if (status >= 500) return unreachable()
  return new ApiError(status, 'unexpected_answer', 'Something went wrong. Please try again.')
}

type SignInAgain = (signal?: AbortSignal) => Promise<void>
let signInAgain: SignInAgain | null = null

/** While somebody is signed in, this is asked when the server says the session has ended.
 * It resolves once the person has signed in again; the refused request is then sent anew.
 * That is safe: a request answered with "not_signed_in" has changed nothing. */
export function onSessionEnded(handler: SignInAgain | null): void {
  signInAgain = handler
}

/** Runs one request, and once more after signing in again if the session had ended. */
export async function withSession<T>(send: () => Promise<T>, signal?: AbortSignal): Promise<T> {
  for (;;) {
    try {
      return await send()
    } catch (error) {
      const ended = error instanceof ApiError && error.code === 'not_signed_in'
      if (!ended || !signInAgain) throw error
      await signInAgain(signal)
    }
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  json?: unknown
  form?: FormData
  signal?: AbortSignal
}

export function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return withSession(() => requestOnce<T>(path, options), options.signal)
}

/** Without the wait for a new sign-in: for the sign-in requests themselves. */
export async function requestOnce<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', json, form, signal } = options
  let status: number
  let ok: boolean
  let body: string
  try {
    const response = await fetch(path, {
      method,
      credentials: 'same-origin',
      headers: json === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: json === undefined ? form : JSON.stringify(json),
      signal,
    })
    status = response.status
    ok = response.ok
    body = await response.text()
  } catch (error) {
    if (signal?.aborted) throw error
    throw unreachable()
  }
  if (!ok) throw errorFrom(status, body)
  if (body === '') return undefined as T
  try {
    return JSON.parse(body) as T
  } catch {
    throw new ApiError(status, 'unexpected_answer', 'Something went wrong. Please try again.')
  }
}

/** A file, to show it inside the page. */
export const requestFile = (path: string, signal?: AbortSignal) =>
  withSession(async () => {
    let response: Response
    try {
      response = await fetch(path, { credentials: 'same-origin', signal })
      if (response.ok) return await response.blob()
    } catch (error) {
      if (signal?.aborted) throw error
      throw unreachable()
    }
    throw errorFrom(response.status, await response.text())
  }, signal)

export interface Health {
  status: string
  database: string
}

export const getHealth = (signal?: AbortSignal) => request<Health>('/api/health', { signal })
