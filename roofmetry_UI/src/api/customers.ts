import type { Followed } from '../visitors/api.ts'
import { request, requestFile } from './client.ts'
import type { Product } from './reports.ts'

// --- for the team ---

export interface Customer {
  id: string
  email: string
  since: string
  requests: number
  projects: number
}

export interface Shared {
  customer_id: string | null
  email: string | null
}

export const listCustomers = (signal?: AbortSignal) => request<Customer[]>('/api/customers', { signal })
export const inviteCustomer = (email: string) => request<void>('/api/customers', { method: 'POST', json: { email } })
export const sharedWith = (project: string, signal?: AbortSignal) =>
  request<Shared>(`/api/projects/${project}/customer`, { signal })
export const shareProject = (project: string, customer_id: string | null) =>
  request<Shared>(`/api/projects/${project}/customer`, { method: 'PUT', json: { customer_id } })

// --- for the customer ---

export interface MyRequest extends Followed {
  id: string
  follow_url: string
}

export interface MyProject {
  id: string
  address: string
  ready: boolean
  reports: Product[]
}

export const myRequests = (signal?: AbortSignal) =>
  request<{ requests: MyRequest[]; projects: MyProject[] }>('/api/my/requests', { signal })
export const myReport = (kind: 'requests' | 'projects', id: string, product: Product) =>
  requestFile(`/api/my/${kind}/${id}/report/${product}`)
export const myForm = (signal?: AbortSignal) => request<{ company: string }>('/api/my/form', { signal })
