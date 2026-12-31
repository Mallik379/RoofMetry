import { request, requestFile } from './client.ts'

/** One finished PDF. It never changes; a new one gets the next version. */
export type Product = 'roof' | 'gutter' | 'fascia' | 'siding' | 'commercial'

export interface Report {
  id: string
  product: Product
  version: number
  measurement_version: number
  size_bytes: number
  created_at: string
  /** Why there is this version: another confirmed roof, new values from the site, or only
   * made again. */
  reason: 'first' | 'roof' | 'site' | 'again'
}

export interface ReportList {
  customer: string
  /** Newest first. */
  reports: Report[]
  /** What a report can be made of now. */
  products: Product[]
  /** A value from the site is newer than the newest roof report. */
  new_site_values: boolean
}

export const listReports = (project: string, signal?: AbortSignal) =>
  request<ReportList>(`/api/projects/${project}/reports`, { signal })

export const makeReport = (
  project: string,
  what: { product: Product; customer: string; waste_pct: number },
) =>
  request<Report>(`/api/projects/${project}/reports`, {
    method: 'POST',
    json: what,
  })

/** A confirmed roof as a file for other programs. */
export const exportAddress = (project: string, kind: 'csv' | 'json' | 'geojson' | 'dxf', version: number) =>
  `/api/projects/${project}/export/${kind}?version=${version}`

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
