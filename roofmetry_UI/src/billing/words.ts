import type { Entry } from '../api/billing.ts'
import { ORDERABLE, type Orderable } from '../products/names.ts'

export const credits = (n: number) => `${n.toLocaleString('en-US')} ${Math.abs(n) === 1 ? 'credit' : 'credits'}`

const product = (name: string | null) => (name ? (ORDERABLE[name as Orderable] ?? name) : '')

/** Title and second line of one movement. */
export function movement({ reason, product: p, project_name }: Entry): [string, string] {
  switch (reason) {
    case 'purchase': return ['Credits bought', '']
    case 'refund': return ['Payment refunded', 'The credits went back with it']
    case 'grant': return ['Given by us', '']
    case 'measurement': return [project_name ?? 'A deleted project', `${product(p)}, first confirmation`]
    case 'returned': return [project_name ?? 'A deleted project', `${product(p)}, credits returned`]
  }
}

/** "+25" or "−1" */
export const signed = (n: number) => `${n > 0 ? '+' : '−'}${Math.abs(n).toLocaleString('en-US')}`

/** Newest movement that a payment made. Coming back from the payment page, a newer one
 * than before is the proof that the money arrived. */
export const newestPurchase = (entries: Entry[]) =>
  entries.reduce((id, e) => (e.reason === 'purchase' && e.id > id ? e.id : id), 0)
