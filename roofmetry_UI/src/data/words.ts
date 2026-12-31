import type { WouldGo } from '../api/yourData.ts'

/** Offered times in days; the server takes 30 to 3650. */
export const TIMES = [90, 180, 365, 730, 1095, 1825, 3650]

export function timeName(days: number | null): string {
  if (days === null) return 'Never'
  if (days % 365 === 0) return days === 365 ? '1 year' : `${days / 365} years`
  return `${days} days`
}

/** The offered times, and the one that is set when it is another. */
export const timesWith = (now: number | null) =>
  now === null || TIMES.includes(now) ? TIMES : [...TIMES, now].sort((a, b) => a - b)

const count = (n: number, one: string) => `${n.toLocaleString('en-US')} ${n === 1 ? one : `${one}s`}`

/** "3 projects and 1 request" */
export const amounts = ({ projects, requests }: WouldGo) => `${count(projects, 'project')} and ${count(requests, 'request')}`

export function size(bytes: number): string {
  if (bytes < 1_000_000) return `${Math.max(1, Math.round(bytes / 1000))} KB`
  if (bytes < 1_000_000_000) return `${(bytes / 1_000_000).toFixed(1)} MB`
  return `${(bytes / 1_000_000_000).toFixed(1)} GB`
}
