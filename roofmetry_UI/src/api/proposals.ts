import type { Reference } from '../editor/types.ts'
import type { Point } from '../viewer/view.ts'
import { request } from './client.ts'

export interface FoundFace {
  id: string
  corners: string[]
  /** 1 is the roof: the largest set of faces that touch. Others are often the title block. */
  group: number
  pitch12: number | null
  /** Written in the face, or in a note that counts for all. */
  pitch_from: 'face' | 'note' | null
}

/** What was read from an uploaded drawing. Nothing of it counts until a person takes it. */
export interface Proposals {
  /** `nothing` is a scan or a photo. */
  status: 'found' | 'nothing' | 'failed'
  code: string | null
  message: string | null
  corners: Record<string, Point>
  faces: FoundFace[]
  scale: {
    words: string
    from: 'words' | 'units' | 'dimensions'
    m_per_px: number
    /** Two lengths that set this scale. */
    references: Reference[]
  } | null
  dimensions: { found: number; agree: number }
  warnings: { code: string; message: string }[]
}

export const getProposals = (project: string, signal?: AbortSignal) =>
  request<Proposals>(`/api/projects/${project}/proposals`, { signal })
