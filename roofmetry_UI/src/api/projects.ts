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
}

export interface ProjectDetail extends Omit<ProjectSummary, 'area_m2'> {
  outline: Partial<Outline>
  result: Partial<Result>
}

export const listProjects = (signal?: AbortSignal) =>
  request<ProjectSummary[]>('/api/projects', { signal })

export const getProject = (id: string, signal?: AbortSignal) =>
  request<ProjectDetail>(`/api/projects/${id}`, { signal })

export const deleteProject = (id: string) =>
  request<void>(`/api/projects/${id}`, { method: 'DELETE' })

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

export function imageUrl(project: ProjectDetail, version: 'original' | 'brightened' = 'original') {
  // The page is not read by the server; it makes the browser fetch another page anew.
  return `/api/projects/${project.id}/image?version=${version}&page=${project.image?.page ?? 1}`
}
