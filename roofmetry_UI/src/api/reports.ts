import { request, requestFile } from './client.ts'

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

export const getReport = (id: string, signal?: AbortSignal) => requestFile(reportAddress(id), signal)

export const SIDES = ['north', 'south', 'east', 'west'] as const
export type Side = (typeof SIDES)[number]

export interface SidePhoto {
  side: Side
  taken_on: string | null
  /** Changes with every new photo. */
  tag: string
}

const sides = (project: string) => `/api/projects/${project}/side-photos`

export const listSidePhotos = (project: string, signal?: AbortSignal) =>
  request<SidePhoto[]>(sides(project), { signal })

export function putSidePhoto(project: string, side: Side, file: File) {
  const form = new FormData()
  form.append('file', file)
  return request<SidePhoto>(`${sides(project)}/${side}`, { method: 'PUT', form })
}

export const removeSidePhoto = (project: string, side: Side) =>
  request<void>(`${sides(project)}/${side}`, { method: 'DELETE' })

export const sidePhotoAddress = (project: string, photo: SidePhoto) =>
  `${sides(project)}/${photo.side}?v=${photo.tag}`
