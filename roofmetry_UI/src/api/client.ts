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

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'DELETE'
  json?: unknown
  signal?: AbortSignal
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', json, signal } = options
  let status: number
  let ok: boolean
  let body: string
  try {
    const response = await fetch(path, {
      method,
      credentials: 'same-origin',
      headers: json === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: json === undefined ? undefined : JSON.stringify(json),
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

export interface Health {
  status: string
  database: string
}

export const getHealth = (signal?: AbortSignal) => request<Health>('/api/health', { signal })
