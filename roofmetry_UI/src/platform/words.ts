import type { Check } from '../api/platform.ts'

/** The names the server uses for its checks and sources, in plain words. */
const NAMES: Record<string, string> = {
  jobs: 'Preparing projects',
  emails: 'Sending emails',
  webhooks: 'Sending webhooks',
  storage: 'Room for files',
  database: 'Database',
  backups: 'Backups',
  ledger: 'Credits and payments agree',
  websites: 'Websites of customers',
  old_data: 'Erasing old data',
}
const SOURCES: Record<string, string> = {
  'kyfromabove-ortho': 'KyFromAbove',
  'kyfromabove-lidar': 'KyFromAbove',
  'njogis-ortho': 'New Jersey',
  'missouri-msdis-ortho': 'Missouri',
  'vermont-vcgi-ortho': 'Vermont',
  'palm-beach-county-ortho': 'Palm Beach County',
  'florida-fdot-ortho': 'Florida',
  'alachua-county-ortho': 'Alachua County',
  'usgs-naip-plus': 'USGS NAIP Plus',
  'usgs-3dep': 'USGS 3DEP',
  'us-census': 'US Census',
  overture: 'Overture Maps',
}
const KINDS: Record<string, string> = { photos: 'photos', heights: 'heights', address: 'addresses' }

export const sourceName = (name: string) => SOURCES[name] ?? name

/** For a check or the source of an alert, such as "photos:njogis-ortho". A name that is not
 * known here is shown as the server writes it. */
export function checkName(name: string): string {
  const [kind, source] = name.split(':')
  if (kind === 'payment') return 'A payment'
  if (source && KINDS[kind!]) return `${sourceName(source)}, ${KINDS[kind!]}`
  return NAMES[name] ?? name
}

/** Only about a payment there is something to approve. */
export const isPayment = (source: string) => source.startsWith('payment:')

/** Facts of an alert, without empty ones: "amount minor: 2000". */
export const factWords = (facts: Record<string, unknown>): [string, string][] =>
  Object.entries(facts)
    .filter(([, v]) => v !== null && v !== '')
    .map(([k, v]) => [k.replaceAll('_', ' '), typeof v === 'object' ? JSON.stringify(v) : String(v)])

export function every(minutes: number): string {
  if (minutes % 1440 === 0) return minutes === 1440 ? 'Every day' : `Every ${minutes / 1440} days`
  if (minutes % 60 === 0) return minutes === 60 ? 'Every hour' : `Every ${minutes / 60} hours`
  return `Every ${minutes} minutes`
}

/** Checks that were asked to run and have no newer result yet. `asked` holds the time of
 * the result before. */
export const stillWaiting = (asked: Record<string, string | null>, checks: Check[]) =>
  checks.filter((c) => c.name in asked && (c.last?.at ?? null) === asked[c.name]).map((c) => c.name)
