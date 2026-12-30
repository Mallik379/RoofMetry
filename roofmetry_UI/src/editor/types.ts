/** The shapes shared with the backend: "Shared contract" in docs/prompts/02-backend-api.md. */
import type { Point } from '../viewer/view.ts'

export const EDGE_TYPES = [
  'ridge', 'hip', 'valley', 'eave', 'rake', 'high_edge', 'flat_edge', 'pitch_break',
  'wall_flashing', 'step_flashing',
] as const
export type EdgeType = (typeof EDGE_TYPES)[number]
export type Review = 'confirmed' | 'estimated'

export interface Reference {
  id: string
  a: Point
  b: Point
  length_m: number
}

export interface Section {
  id: string
  label: string
  corners: string[]
  pitch12: number | null
  low_edge: [string, string] | null
  downhill_deg: number | null
  pitch_source: 'person' | 'heights' | null
}

export interface EdgeNote {
  type: EdgeType | null
  review: Review | null
}

export interface Outline {
  references: Reference[]
  corners: Record<string, Point>
  sections: Section[]
  edge_notes: Record<string, EdgeNote>
  waste_pct: number
  draft: 'unchecked' | 'checked' | null
}

export interface EdgeResult {
  key: string
  a: Point
  b: Point
  sections: string[]
  type: EdgeType | null
  suggested_type: EdgeType | null
  plan_length_m: number | null
  length_m: number | null
  unclear: 'shadow' | 'no_clear_line' | null
  review: Review | null
}

export interface Issue {
  level: 'blocker' | 'warning'
  code: string
  message: string
  section_id: string | null
  edge_key: string | null
}

/** How good the photo is for the roof as it is drawn now; checked again with every change. */
export interface PhotoQuality {
  level: 'good' | 'fair' | 'poor'
  score: number
  border_visible: number | null
  reasons: string[]
  checked_on: 'map' | 'drawing'
}

export interface Result {
  engine_version: string
  scale: {
    source: 'lengths' | 'map' | null
    m_per_px: number | null
    references: {
      id: string
      given_m: number
      measured_m: number | null
      error_pct: number | null
    }[]
  }
  sections: {
    id: string
    label: string
    pitch12: number | null
    plan_area_m2: number | null
    area_m2: number | null
  }[]
  edges: EdgeResult[]
  totals: {
    plan_area_m2: number | null
    area_m2: number | null
    waste_pct: number
    area_with_waste_m2: number | null
    lengths: Partial<Record<EdgeType, { count: number; length_m: number; estimated_m: number }>>
    by_pitch: { pitch12: number; area_m2: number }[]
    estimated_share: number | null
  }
  issues: Issue[]
  can_confirm: boolean
  roof_quality?: { blur: number | null; dark_share: number | null; notes: string[] } | null
  photo_quality?: PhotoQuality | null
}

export const EMPTY_OUTLINE: Outline = {
  references: [],
  corners: {},
  sections: [],
  edge_notes: {},
  waste_pct: 10,
  draft: null,
}

/** A new project has an empty outline `{}`; older ones may lack newer fields. */
export function readOutline(data: Partial<Outline>): Outline {
  const outline = { ...EMPTY_OUTLINE, ...data }
  return {
    ...outline,
    sections: outline.sections.map((s) => ({ ...s, pitch_source: s.pitch_source ?? null })),
  }
}

export const readResult = (data: Partial<Result>): Result | null =>
  data.scale && data.totals ? (data as Result) : null
