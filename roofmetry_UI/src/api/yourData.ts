import { request } from './client.ts'

export interface Export {
  id: string
  state: 'queued' | 'running' | 'ready' | 'failed'
  size_bytes: number | null
  created_at: string
  expires_at: string | null
}

export interface YourData {
  projects: number
  requests: number
  /** Null: without a limit. */
  keep_days: number | null
  /** Set when the company is closed: the day on which everything is erased. */
  erased_on: string | null
  exports: Export[]
}

export interface WouldGo {
  projects: number
  requests: number
}

export const getYourData = (signal?: AbortSignal) => request<YourData>('/api/data', { signal })
export const askExport = () => request<YourData>('/api/data/exports', { method: 'POST' })
export const exportAddress = (id: string) => `/api/data/exports/${id}/file`
export const getWouldGo = (days: number, signal?: AbortSignal) => request<WouldGo>(`/api/data/keep?days=${days}`, { signal })
export const saveKeep = (days: number | null, password: string) =>
  request<YourData>('/api/data/keep', { method: 'PUT', json: { days, password } })
export const eraseProject = (id: string, password: string) =>
  request<void>(`/api/projects/${id}/erase`, { method: 'POST', json: { password } })
export const closeCompany = (password: string) => request<YourData>('/api/data/close', { method: 'POST', json: { password } })
export const keepCompany = () => request<YourData>('/api/data/keep-company', { method: 'POST' })
