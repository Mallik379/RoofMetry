import type { Units } from '../units.ts'

/** What both ways of starting a project share, so nothing is typed twice. */
export interface Start {
  how: 'address' | 'upload'
  name: string
  address: string
  units: Units
}

export const readStart = (state: unknown): Start => ({
  how: 'address',
  name: '',
  address: '',
  units: 'ft',
  ...(state as { start?: Partial<Start> } | null)?.start,
})
