import { request } from './client.ts'

interface Count {
  all: number
  last_30_days: number
}

export interface Overview {
  companies: Count
  measurements: Count
  requests: Count
  preparing: number
  waiting_minutes: number
  failed_24_hours: number
  emails_waiting: number
  webhooks_waiting: number
  open_alerts: number
  worker_running: boolean
}

export type CheckState = 'ok' | 'problem' | 'failed'

export interface Check {
  name: string
  every_minutes: number
  next_run: string
  failures: number
  last: { at: string; state: CheckState; says: string } | null
}

export interface Source {
  name: string
  offers: 'photos' | 'heights' | 'addresses'
  area: string
  licence: string
  state: CheckState | 'not_checked'
  says: string
  checked_at: string | null
}

export type Decision = 'noted' | 'approved' | 'rejected'

export interface Alert {
  id: string
  source: string
  what: string
  todo: string
  facts: Record<string, unknown>
  since: string
  last_seen: string
  works_again: boolean
  closed_at: string | null
  decision: Decision | null
  note: string | null
}

export const getOverview = (signal?: AbortSignal) => request<Overview>('/api/platform', { signal })
export const getChecks = (signal?: AbortSignal) => request<Check[]>('/api/platform/checks', { signal })
export const getSources = (signal?: AbortSignal) => request<Source[]>('/api/platform/sources', { signal })
export const getAlerts = (signal?: AbortSignal) => request<Alert[]>('/api/platform/alerts', { signal })
export const getClosedAlerts = (signal?: AbortSignal) => request<Alert[]>('/api/platform/alerts?closed=true', { signal })
export const runCheck = (name: string) =>
  request<{ asked: boolean }>(`/api/platform/checks/${encodeURIComponent(name)}/run`, { method: 'POST' })
export const closeAlert = (id: string, decision: Decision, note: string) =>
  request<Alert>(`/api/platform/alerts/${id}/close`, { method: 'POST', json: { decision, note } })
