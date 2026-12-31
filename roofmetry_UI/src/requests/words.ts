import type { CustomerRequest, RequestState } from '../api/requests.ts'
import { formatChange } from '../dates.ts'
import { formatMoney } from '../money.ts'

export const STATES: { id: RequestState; name: string; badge: string }[] = [
  { id: 'new', name: 'New', badge: 'badge yellow' },
  { id: 'waiting_for_payment', name: 'Waiting for payment', badge: 'badge' },
  { id: 'in_work', name: 'In work', badge: 'badge' },
  { id: 'done', name: 'Done', badge: 'badge confirmed' },
]

/** "12 min ago", "2 hours ago", then the day. */
export function age(iso: string, now = new Date()): string {
  const minutes = Math.floor((now.getTime() - new Date(iso).getTime()) / 60_000)
  if (minutes < 1) return 'Just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 6) return hours === 1 ? '1 hour ago' : `${hours} hours ago`
  return formatChange(iso, now)
}

export const priceOf = ({ amount_minor, currency }: CustomerRequest) =>
  amount_minor === null || !currency ? null : formatMoney(amount_minor, currency)

export const placeOf = ({ address, file_name }: CustomerRequest) =>
  address || (file_name ? `File, ${file_name}` : '')

/** Only a picture can be either; a PDF or DXF is always a drawing. */
export const mayBePhoto = (name: string | null) => name !== null && !/\.(pdf|dxf)$/i.test(name)
