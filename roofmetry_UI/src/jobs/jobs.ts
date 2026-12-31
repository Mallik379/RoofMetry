/** Plain functions for jobs with several buildings. No React in here. */
import type { Job, JobBuilding } from '../api/jobs.ts'

export const MOST = 100
export const MOST_LETTERS = 80

/** "Building 4": the first number nobody uses. */
export function nextName(taken: string[]): string {
  const used = new Set(taken.map((t) => t.trim().toLowerCase()))
  let n = 1
  while (used.has(`building ${n}`)) n++
  return `Building ${n}`
}

/** What is wrong with each name; null when it is fine. The server compares exactly, but two
 * names that differ only in capitals would confuse people. */
export function checkNames(names: string[], taken: string[] = []): (string | null)[] {
  const plain = (s: string) => s.trim().toLowerCase()
  const all = [...names, ...taken].map(plain)
  return names.map((name) => {
    if (!plain(name)) return 'Give this building a name.'
    return all.filter((x) => x === plain(name)).length > 1 ? 'Another building has this name.' : null
  })
}

export const stateWords = ({ state, left_to_do, shape }: JobBuilding): string => {
  if (state === 'confirmed') return 'Confirmed'
  if (state === 'preparing') return 'Preparing'
  if (state === 'failed' && shape.length === 0) return 'Not prepared'
  if (shape.length === 0) return 'Draw by hand'
  if (left_to_do > 0) return left_to_do === 1 ? '1 thing to settle' : `${left_to_do} things to settle`
  return state === 'changed' ? 'Changed, confirm again' : 'Ready to confirm'
}

/** "A", "A and B", "A, B and C". */
export const listWords = (words: string[]) =>
  words.length < 2 ? (words[0] ?? '') : `${words.slice(0, -1).join(', ')} and ${words.at(-1)}`

/** What the combined report would say now. */
export function reportWords(items: JobBuilding[]): string {
  const missing = items.filter((b) => b.state !== 'confirmed').map((b) => b.label)
  if (missing.length === items.length) return 'Confirm at least one building. Then the combined report can be made.'
  if (missing.length === 0) return 'All buildings are confirmed.'
  // A long list says nothing; the table shows them all.
  const names = missing.length > 4 ? `${missing.length} buildings` : listWords(missing)
  return `The combined report can be made now. It names ${names} as missing.`
}

/** The building to work on after this one: the next that a person can do something about,
 * and after the last one the first again. */
export function nextBuilding(job: Pick<Job, 'items'>, project: string): JobBuilding | null {
  const at = job.items.findIndex((b) => b.project_id === project)
  const order = [...job.items.slice(at + 1), ...job.items.slice(0, Math.max(at, 0))]
  return order.find((b) => b.state !== 'confirmed' && b.state !== 'preparing') ?? null
}
