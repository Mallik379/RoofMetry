import type { Point } from '../viewer/view.ts'
import { request } from './client.ts'
import type { ProjectDetail } from './projects.ts'

export type RequestState = 'new' | 'waiting_for_payment' | 'in_work' | 'done'

export interface CustomerRequest {
  id: string
  state: RequestState
  created_at: string
  products: string[]
  address: string
  lon: number | null
  lat: number | null
  /** The building the customer pointed at, in pixels of the quick photo of the place. */
  outline: Point[]
  note: string
  file_name: string | null
  contact_name: string
  contact_email: string
  contact_phone: string
  currency: string | null
  amount_minor: number | null
  paid_at: string | null
  project_id: string | null
  came_from: string
  follow_url: string
}

export interface RequestList {
  requests: CustomerRequest[]
  counts: Record<RequestState | 'erased', number>
}

export const PAGE = 100

export const listRequests = (state: RequestState | null, skip = 0, limit = PAGE, signal?: AbortSignal) =>
  request<RequestList>(
    `/api/requests?${new URLSearchParams({ ...(state && { state }), skip: `${skip}`, limit: `${limit}` })}`,
    { signal },
  )

export const getRequest = (id: string, signal?: AbortSignal) =>
  request<CustomerRequest>(`/api/requests/${id}`, { signal })

export const requestFile = (id: string) => `/api/requests/${id}/file`

export const startRequest = (id: string, source_kind: 'photo' | 'drawing', without_payment: boolean) =>
  request<ProjectDetail>(`/api/requests/${id}/start`, { method: 'POST', json: { source_kind, without_payment } })

export const eraseRequest = (id: string) => request<void>(`/api/requests/${id}`, { method: 'DELETE' })
