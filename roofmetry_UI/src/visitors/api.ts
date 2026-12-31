import { errorFrom, requestOnce, unreachable } from '../api/client.ts'
import type { Product } from '../api/reports.ts'
import type { RequestState } from '../api/requests.ts'
import type { Point } from '../viewer/view.ts'

/** What a customer may know about their request. */
export interface Followed {
  company: string
  contact: string
  colour: string
  logo: boolean
  products: string[]
  address: string
  file_name: string | null
  /** The building they chose, in pixels of the photo. */
  outline: Point[]
  photo: boolean
  asked_on: string
  state: RequestState
  words: string
  steps: { name: 'received' | 'paid' | 'being_measured' | 'ready'; words: string; done: boolean; at: string | null }[]
  currency: string | null
  amount_minor: number | null
  paid: boolean
  can_pay: boolean
  automatic: boolean
  reports: Product[]
}

/** The private part of a link goes in the body, so it stands in no log. */
const post = <T>(path: string, json: object, signal?: AbortSignal) =>
  requestOnce<T>(`/api/public/${path}`, { method: 'POST', json, signal })

export const follow = (token: string, signal?: AbortSignal) => post<Followed>('follow', { token }, signal)
export const payRequest = (token: string) => post<{ url: string }>('follow/pay', { token })
export const askForAccount = (token: string) => post<void>('follow/account', { token })

export interface AskedFor {
  company: string
  contact: string
  colour: string
  amount: string
  state: 'open' | 'paid' | 'refunded'
}

export const openPayLink = (token: string, signal?: AbortSignal) => post<AskedFor>('pay/open', { token }, signal)
export const payLink = (token: string) => post<{ url: string }>('pay', { token })

async function file(path: string, json: object, signal?: AbortSignal) {
  let response: Response
  try {
    response = await fetch(`/api/public/${path}`, {
      method: 'POST', signal, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(json),
    })
    if (response.ok) return { blob: await response.blob(), headers: response.headers }
  } catch (error) {
    if (signal?.aborted) throw error
    throw unreachable()
  }
  throw errorFrom(response.status, await response.text())
}

export const followLogo = (token: string, signal?: AbortSignal) => file('follow/logo', { token }, signal)
export const followPhoto = (token: string, signal?: AbortSignal) => file('follow/photo', { token }, signal)
export const followReport = (token: string, product: Product) => file('follow/report', { token, product })
