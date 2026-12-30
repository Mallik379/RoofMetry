import type { Units } from '../units.ts'
import type { Point } from '../viewer/view.ts'
import { request } from './client.ts'
import type { ProjectDetail } from './projects.ts'

export interface Place {
  label: string
  match: 'exact' | 'approximate'
  lon: number
  lat: number
  attribution: string
}

export interface Building {
  id: string
  /** Pixels of the quick photo. */
  corners: Point[]
  contains_point: boolean
  distance_m: number
}

export interface Nearby {
  photo: {
    url: string
    width_px: number
    height_px: number
    attribution: string
    /** Good enough to pick the building only: the photo server of the area is down. */
    rough: boolean
  } | null
  buildings: Building[]
  attribution: string
}

export const searchAddress = (text: string) =>
  request<{ matches: Place[]; note: string | null }>(
    `/api/address/search?${new URLSearchParams({ q: text })}`,
  )

export const findBuildings = ({ lon, lat }: Place) =>
  request<Nearby>(`/api/address/buildings?${new URLSearchParams({ lon: `${lon}`, lat: `${lat}` })}`)

/** A building of the map, or the middle of one that has no outline. */
export type Chosen = { building_id: string } | { building_id: null; x: number; y: number }

export const createFromAddress = (
  name: string, units: Units, { label, match, lon, lat }: Place, chosen: Chosen,
) =>
  request<ProjectDetail>('/api/projects/from-address', {
    method: 'POST',
    json: { name, display_units: units, label, match, lon, lat, ...chosen },
  })
