import type { Units } from '../units.ts'
import type { Place } from './address.ts'
import { request } from './client.ts'

/** One building of a job. It is an ordinary project. */
export interface JobBuilding {
  project_id: string
  label: string
  state: 'preparing' | 'failed' | 'open' | 'changed' | 'confirmed'
  note: string | null
  /** Of the confirmed roof. */
  area_m2: number | null
  /** Of a drawing that is not confirmed. */
  draft_area_m2: number | null
  /** How much must be settled before it can be confirmed. */
  left_to_do: number
  /** The sections, in pixels of its picture. */
  shape: [number, number][][]
}

export interface JobReport {
  id: string
  version: number
  size_bytes: number
  created_at: string
}

export interface JobSummary {
  id: string
  name: string
  address: string
  customer: string
  created_at: string
  buildings: number
  confirmed: number
}

export interface Job extends JobSummary {
  area_m2: number
  area_with_waste_m2: number
  /** Null when the buildings differ. */
  waste_pct: number | null
  display_units: Units
  items: JobBuilding[]
  reports: JobReport[]
}

/** Picked on the photo, clicked where the map has no outline, or uploaded before. */
export type NewBuilding = { label: string } & (
  | { building_id: string } | { x: number; y: number } | { project_id: string }
)

export interface NewJob {
  name: string
  address: string
  display_units: Units
  place?: Place
  buildings: NewBuilding[]
}

export const listJobs = (signal?: AbortSignal) => request<JobSummary[]>('/api/groups', { signal })

export const getJob = (id: string, signal?: AbortSignal) => request<Job>(`/api/groups/${id}`, { signal })

export const createJob = (job: NewJob) => request<Job>('/api/groups', { method: 'POST', json: job })

export const addBuildings = (id: string, more: Pick<NewJob, 'display_units' | 'place' | 'buildings'>) =>
  request<Job>(`/api/groups/${id}/buildings`, { method: 'POST', json: more })

/** The project stays; it is only no longer part of the job. */
export const takeOut = (id: string, project: string) =>
  request<Job>(`/api/groups/${id}/buildings/${project}`, { method: 'DELETE' })

export const deleteJob = (id: string) => request<void>(`/api/groups/${id}`, { method: 'DELETE' })

export const makeJobReport = (id: string) =>
  request<JobReport>(`/api/groups/${id}/reports`, { method: 'POST' })
