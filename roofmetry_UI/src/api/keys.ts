import { request } from './client.ts'

export type Right = 'projects:read' | 'projects:write' | 'address:read'

export const RIGHTS: Record<Right, string> = {
  'projects:read': 'Read projects',
  'projects:write': 'Create projects',
  'address:read': 'Look up addresses',
}

export interface Key {
  id: string
  name: string
  starts_with: string
  scopes: Right[]
  made_by: string | null
  created_at: string
  last_used_at: string | null
  works: boolean
}

export const listKeys = (signal?: AbortSignal) => request<Key[]>('/api/keys', { signal })
export const makeKey = (name: string, scopes: Right[]) =>
  request<Key & { key: string }>('/api/keys', { method: 'POST', json: { name, scopes } })
export const stopKey = (id: string) => request<void>(`/api/keys/${id}`, { method: 'DELETE' })

export const getUsage = (signal?: AbortSignal) =>
  request<{ day: string; calls: number }[]>('/api/usage?days=30', { signal })

export interface Webhook {
  id: string
  url: string
  disabled: boolean
  created_at: string
}

export interface Delivery {
  id: string
  event: string
  status: 'queued' | 'sent' | 'failed'
  attempts: number
  last_error: string | null
  created_at: string
  next_try: string | null
}

const hooks = '/api/webhooks'
export const listWebhooks = (signal?: AbortSignal) => request<Webhook[]>(hooks, { signal })
export const addWebhook = (url: string) =>
  request<Webhook & { secret: string }>(hooks, { method: 'POST', json: { url } })
export const switchWebhook = (id: string, disabled: boolean) =>
  request<Webhook>(`${hooks}/${id}`, { method: 'PUT', json: { disabled } })
export const removeWebhook = (id: string) => request<void>(`${hooks}/${id}`, { method: 'DELETE' })
export const listDeliveries = (id: string, signal?: AbortSignal) =>
  request<Delivery[]>(`${hooks}/${id}/deliveries?limit=10`, { signal })
export const sendTest = (id: string) => request<Delivery>(`${hooks}/${id}/test`, { method: 'POST' })
export const sendAgain = (id: string, delivery: string) =>
  request<Delivery>(`${hooks}/${id}/deliveries/${delivery}/again`, { method: 'POST' })
