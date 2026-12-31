import { request } from './client.ts'
import type { Orderable } from '../products/names.ts'

export interface Site {
  id: string
  domain: string
  state: 'working' | 'not_proved' | 'switched_off'
  /** What is missing, or what was wrong at the last check. */
  problem: string
  checked_at: string | null
  proof: { path: string; content: string }
  script: string
}

export interface RequestPage {
  slug: string
  url: string
  open: boolean
}

export const getWebsites = (signal?: AbortSignal) =>
  request<{ page: RequestPage; sites: Site[] }>('/api/websites', { signal })
export const changePage = (slug: string, open: boolean) =>
  request<RequestPage>('/api/websites/page', { method: 'PUT', json: { slug, open } })
export const addSite = (domain: string) => request<Site>('/api/websites', { method: 'POST', json: { domain } })
export const checkSite = (id: string) => request<Site>(`/api/websites/${id}/check`, { method: 'POST' })
export const removeSite = (id: string) => request<void>(`/api/websites/${id}`, { method: 'DELETE' })
export const pluginOf = (id: string) => `/api/websites/${id}/plugin`

export const CURRENCIES = {
  USD: 'US dollar', CAD: 'Canadian dollar', EUR: 'Euro', GBP: 'British pound',
  AUD: 'Australian dollar', INR: 'Indian rupee',
} as const
export type Currency = keyof typeof CURRENCIES

export interface Ordering {
  products: Orderable[]
  currency: Currency
  prices: Partial<Record<Orderable, number>>
  customer_payment: boolean
  customer_reports: boolean
  auto_prepare: boolean
  auto_confirm: boolean
  notify_email: string
}

export type OrderingNow = Ordering & { auto_confirm_allowed: boolean }

export const getOrdering = (signal?: AbortSignal) => request<OrderingNow>('/api/ordering', { signal })
export const saveOrdering = (ordering: Ordering) =>
  request<OrderingNow>('/api/ordering', { method: 'PUT', json: ordering })
