import type { Outline, Result } from '../editor/types.ts'
import type { Units } from '../units.ts'
import { errorFrom, request, unreachable, withSession } from './client.ts'

export interface ProjectImage {
  source_kind: 'photo' | 'drawing'
  file_name: string
  page: number
  page_count: number
  width_px: number
  height_px: number
  quality: { blur?: number | null; dark_share?: number | null; notes?: string[] }
}

export type PrepStatus = 'queued' | 'running' | 'ready' | 'failed'

/** Of a project that began with an address. */
export interface ProjectLocation {
  label: string
  match: 'exact' | 'approximate'
  lon: number
  lat: number
  prep: { status: PrepStatus; step: '' | 'photos' | 'heights' | 'drawing'; error: string | null }
  /** Better photos may come, and nobody has changed the drawing. */
  can_look_again?: boolean
  heights: {
    provider: string | null
    captured: string | null
    captured_from: string | null
    captured_to: string | null
    attribution: string | null
  } | null
}

/** One photo to choose from. An upload has just its own image. */
export interface ImageChoice {
  id: string
  selected: boolean
  provider: string | null
  width_px: number
  height_px: number
  captured_from: string | null
  captured_to: string | null
  m_per_px: number | null
  source_m_per_px: number | null
  attribution: string | null
  rating: { usable?: boolean; border_visible?: number | null; reasons?: string[] }
}

export interface ProjectSummary {
  id: string
  name: string
  address: string
  display_units: Units
  status: 'draft' | 'confirmed'
  created_at: string
  updated_at: string
  image: ProjectImage | null
  revision: number
  area_m2: number | null
  prep_status: PrepStatus | null
}

/** The job with several buildings that a project is part of. */
export interface JobOf {
  id: string
  name: string
  /** Of this building. */
  label: string
}

export interface ProjectDetail extends Omit<ProjectSummary, 'area_m2' | 'prep_status'> {
  outline: Partial<Outline>
  result: Partial<Result>
  location: ProjectLocation | null
  images: ImageChoice[]
  group: JobOf | null
}

export const listProjects = (signal?: AbortSignal) =>
  request<ProjectSummary[]>('/api/projects', { signal })

export const getProject = (id: string, signal?: AbortSignal) =>
  request<ProjectDetail>(`/api/projects/${id}`, { signal })

export const deleteProject = (id: string) =>
  request<void>(`/api/projects/${id}`, { method: 'DELETE' })

/** Prepares an address project again, after a failure. */
export const prepareAgain = (id: string) =>
  request<ProjectDetail>(`/api/projects/${id}/prepare`, { method: 'POST' })

/** Draws on another photo of this project from now on. */
export const pickPhoto = (id: string, image_id: string, revision: number) =>
  request<ProjectDetail>(`/api/projects/${id}/image`, { method: 'PUT', json: { image_id, revision } })

/** Draws the roof automatically again, in place of what is drawn. */
export const goBackToDraft = (id: string, revision: number) =>
  request<ProjectDetail>(`/api/projects/${id}/draft`, { method: 'POST', json: { revision } })

export const changePage = (id: string, page: number) =>
  request<ProjectDetail>(`/api/projects/${id}/page`, { method: 'PUT', json: { page } })

export interface NewProject {
  name: string
  address: string
  display_units: Units
  source_kind: 'photo' | 'drawing'
  file: File
}

/** Creates a project. `onProgress` gets the sent share, 0 to 1. */
export function createProject(
  project: NewProject,
  onProgress: (share: number) => void,
  signal: AbortSignal,
): Promise<ProjectDetail> {
  const form = new FormData()
  for (const [key, value] of Object.entries(project)) form.append(key, value as string | File)
  return withSession(
    () =>
      // fetch cannot report how much of an upload has been sent.
      new Promise<ProjectDetail>((resolve, reject) => {
        const xhr = new XMLHttpRequest()
        const stop = () => xhr.abort()
        signal.addEventListener('abort', stop)
        xhr.open('POST', '/api/projects')
        xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
        xhr.onload = () => {
          if (xhr.status !== 201) reject(errorFrom(xhr.status, xhr.responseText))
          else resolve(JSON.parse(xhr.responseText) as ProjectDetail)
        }
        xhr.onerror = () => reject(unreachable())
        xhr.onabort = () => reject(new DOMException('stopped', 'AbortError'))
        xhr.onloadend = () => signal.removeEventListener('abort', stop)
        xhr.send(form)
      }),
    signal,
  )
}

export function imageUrl(
  project: ProjectDetail,
  version: 'original' | 'brightened' = 'original',
  image = project.images.find((i) => i.selected)?.id,
) {
  // The page is not read by the server; it makes the browser fetch another page anew.
  const id = image ? `&image_id=${image}` : ''
  return `/api/projects/${project.id}/image?version=${version}&page=${project.image?.page ?? 1}${id}`
}
