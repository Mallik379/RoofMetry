import type { Point } from '../viewer/view.ts'
import { request } from './client.ts'

export interface Doubt {
  edge_key: string
  reason: string
  /** Where the service would draw the border, in image pixels. Null: only a doubt. */
  line: { a: Point; b: Point } | null
  decision: 'used' | 'kept' | null
}

export interface SecondLook {
  id: string
  /** The drawing it was about. */
  revision: number
  service: string
  asked_at: string
  borders: Doubt[]
}

export interface SecondLooks {
  /** Who gets the photo. Null: switched off. */
  service: string | null
  left_today: number
  /** Newest first. */
  looks: SecondLook[]
}

const path = (project: string) => `/api/projects/${project}/second-looks`
export const getSecondLooks = (project: string, signal?: AbortSignal) => request<SecondLooks>(path(project), { signal })
export const askSecondLook = (project: string, revision: number) =>
  request<SecondLook>(path(project), { method: 'POST', json: { revision } })
export const noteDecision = (project: string, look: string, edge_key: string, decision: 'used' | 'kept') =>
  request<SecondLook>(`${path(project)}/${look}/decision`, { method: 'PUT', json: { edge_key, decision } })
