import { request } from './client.ts'

/** One confirmed version. It never changes. */
export interface Measurement {
  id: string
  version: number
  outline_revision: number | null
  plan_area_m2: number
  area_m2: number
  estimated_share: number
  created_at: string
}

/** Newest first. */
export const listMeasurements = (project: string, signal?: AbortSignal) =>
  request<Measurement[]>(`/api/projects/${project}/measurements`, { signal })

export const confirmMeasurement = (project: string, revision: number) =>
  request<Measurement>(`/api/projects/${project}/confirm`, { method: 'POST', json: { revision } })
