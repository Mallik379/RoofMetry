import type { ProjectDetail } from '../api/projects.ts'
import type { Units } from '../units.ts'

/** What both ways of starting a project share, so nothing is typed twice. */
export interface Start {
  how: 'address' | 'upload' | 'several'
  name: string
  address: string
  units: Units
  /** Buildings are added to this job, instead of starting something new. */
  job?: { id: string; name: string; labels: string[] }
}

/** Goes on with an own photo for a roof that was looked up by its address. */
export const uploadFor = (project: ProjectDetail): Start => ({
  how: 'upload', name: project.name, address: project.address, units: project.display_units,
})

export const readStart = (state: unknown): Start => ({
  how: 'address',
  name: '',
  address: '',
  units: 'ft',
  ...(state as { start?: Partial<Start> } | null)?.start,
})
