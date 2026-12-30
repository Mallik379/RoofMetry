import { request } from './client.ts'

/** One finished PDF. It never changes; a new one gets the next version. */
export interface Report {
  id: string
  product: string
  version: number
  measurement_version: number
  size_bytes: number
  created_at: string
}

export interface ReportList {
  customer: string
  /** Newest first. */
  reports: Report[]
}

export const listReports = (project: string, signal?: AbortSignal) =>
  request<ReportList>(`/api/projects/${project}/reports`, { signal })

export const makeReport = (project: string, customer: string) =>
  request<Report>(`/api/projects/${project}/reports`, {
    method: 'POST',
    json: { product: 'roof', customer },
  })

export const reportAddress = (id: string) => `/api/reports/${id}/download`
