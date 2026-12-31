import type { Result } from '../editor/types.ts'
import { request } from './client.ts'

/** A number measured on site, in metres, square metres or rise per 12. */
export interface Check {
  key: string
  /** Null when the confirmed roof has no such border any more. */
  label: string | null
  /** What the app said when the value was entered. */
  calculated: number | null
  value: number
  unit: 'm' | 'm2' | 'pitch12' | 'count'
  note: string
  created_at: string
}

export interface NewCheck {
  key: string
  value: number
  unit: 'm' | 'sqft' | 'squares' | 'm2' | 'pitch12'
  note: string
}

const address = (project: string) => `/api/projects/${project}/checked-values`

/** The newest value for every number. */
export const listChecks = (project: string, signal?: AbortSignal) =>
  request<Check[]>(address(project), { signal })

/** Answers with the new result too: it has a warning when a border does not fit. */
export const addCheck = (project: string, check: NewCheck) =>
  request<{ check: Check; result: Result }>(address(project), { method: 'POST', json: check })
