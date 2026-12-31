/** How reports are named, and when one is out of date. Plain functions, no React. */
import type { Product, Report } from '../api/reports.ts'

export const PRODUCT_NAMES: Record<Product, string> = {
  roof: 'Roof',
  gutter: 'Gutters',
  fascia: 'Fascia',
  siding: 'Siding',
  commercial: 'Commercial roof',
}

export const REASONS: Record<Report['reason'], string> = {
  first: 'The first one',
  roof: 'The roof was changed',
  site: 'New values from the site',
  again: 'Made again',
}

/** "Report 2", or "Gutters report 1" for the other products. */
export const nameOfReport = ({ product, version }: Pick<Report, 'product' | 'version'>) =>
  product === 'roof' ? `Report ${version}` : `${PRODUCT_NAMES[product]} report ${version}`

/** Does the newest report of a product show an older roof than the one there is now? */
export function isOutOfDate(reports: Report[], latest: number | null, confirmed: boolean): boolean {
  const newest = new Map<Product, Report>()
  for (const r of reports) if (!newest.has(r.product)) newest.set(r.product, r)
  return newest.size > 0 && (!confirmed || [...newest.values()].some((r) => r.measurement_version !== latest))
}

/** The levels of the report's waste table, with the one the roof was confirmed with. */
export const wasteLevels = (chosen: number) =>
  [...new Set([0, 5, 10, 12, 15, 17, 20, chosen])].sort((a, b) => a - b)
