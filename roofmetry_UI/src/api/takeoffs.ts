import { ApiError, request } from './client.ts'
import type { Product } from './reports.ts'

export type ProductId = Exclude<Product, 'roof'>

/** One number, in metres, square metres or pieces. */
export interface TakeoffLine {
  key: string
  label: string
  /** Null when it is unavailable; `how` then says what to enter. */
  value: number | null
  unit: 'm' | 'm2' | 'count' | 'pct'
  status: 'calculated' | 'proposed' | 'estimated' | 'unavailable'
  how: string
}

export interface TakeoffIssue {
  level: 'blocker' | 'warning' | 'info'
  code: string
  message: string
}

/** A place on an eave: `t` runs from 0 at the corner named first in the key to 1. */
export interface Downspout {
  edge: string
  t: number
}

export interface GutterOptions {
  ft_per_downspout: number
  rainfall_in_per_hr: number | null
  downspout: '2x3' | '3x4'
  /** Null: where the app proposes them. */
  downspouts: Downspout[] | null
}

export interface FasciaOptions {
  board_length_m: number
  waste_pct: number
  board_height_m: number | null
  overhang_eave_m: number | null
  overhang_rake_m: number | null
}

export interface Opening {
  side: string
  width_m: number
  height_m: number
  count: number
}

export interface SidingOptions {
  eave_height_m: number | null
  /** Where north is on an uploaded picture; 0 is up, 90 is right. */
  north_deg: number | null
  openings: Opening[]
}

type Spot = [number, number]

export interface Parapet {
  edge: string
  height_m: number
}

export interface RoofObject {
  points: Spot[]
  height_m: number | null
  label: string
}

export interface CommercialOptions {
  waste_pct: number
  curb_height_m: number
  /** Null: what the app proposes from the roof heights. */
  parapets: Parapet[] | null
  objects: RoofObject[] | null
  drains: { x: number; y: number }[]
  level_heights: { section: string; height_m: number }[]
}

export interface GutterDrawing {
  runs?: { id: number; edges: string[]; points: Spot[]; closed: boolean; length_m: number }[]
  downspouts?: Downspout[]
}

export interface FasciaDrawing {
  edges?: { key: string; kind: 'level' | 'rake'; a: Spot; b: Spot; length_m: number | null }[]
}

export interface Wall {
  edge: string
  x0: number
  x1: number
  bottom: number
  left: number
  right: number
}

export interface WallSide {
  side: string
  gross_m2: number
  openings_m2: number
  walls: Wall[]
}

export interface SidingDrawing {
  sides?: WallSide[]
  eave_height_m?: number
  height_from?: 'person' | 'heights'
}

export interface Level {
  id: number
  sections: string[]
  area_m2: number
  height_m: number | null
  height_from: 'person' | 'heights' | null
}

export interface CommercialDrawing {
  levels?: Level[]
  falls?: {
    section: string
    fall_in_per_ft: number
    /** 0 is up on the picture; null on a flat part. */
    bearing_deg: number | null
    little_fall: boolean
    x: number
    y: number
  }[]
  parapets?: Parapet[]
  objects?: (RoofObject & { id: number; area_m2: number })[]
}

export interface Products {
  gutter: { options: GutterOptions; drawing: GutterDrawing }
  fascia: { options: FasciaOptions; drawing: FasciaDrawing }
  siding: { options: SidingOptions; drawing: SidingDrawing }
  commercial: { options: CommercialOptions; drawing: CommercialDrawing }
}

export interface Takeoff<P extends ProductId> {
  product: P
  /** The confirmed roof it was worked out from. */
  measurement_version: number
  options: Products[P]['options']
  result: { lines: TakeoffLine[]; drawing: Products[P]['drawing']; issues: TakeoffIssue[] }
}

const address = (project: string, product: ProductId) => `/api/projects/${project}/takeoffs/${product}`

/** Null when it was never worked out. */
export async function getTakeoff<P extends ProductId>(project: string, product: P, signal?: AbortSignal) {
  try {
    return await request<Takeoff<P>>(address(project, product), { signal })
  } catch (error) {
    if (error instanceof ApiError && error.code === 'takeoff_not_found') return null
    throw error
  }
}

/** Options that are left out get the usual values. */
export const putTakeoff = <P extends ProductId>(
  project: string, product: P, options: Partial<Products[P]['options']>,
) => request<Takeoff<P>>(address(project, product), { method: 'PUT', json: options })
