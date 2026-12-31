import { request } from './client.ts'

export interface Billing {
  enabled: boolean
  balance: number
  /** Credits for each product. */
  prices: Record<string, number>
}

export interface Entry {
  id: number
  delta: number
  reason: 'purchase' | 'measurement' | 'returned' | 'refund' | 'grant'
  created_at: string
  product: string | null
  project_id: string | null
  project_name: string | null
}

export interface Receipt {
  payment_id: string
  number: number
  paid_at: string
  credits: number
  amount: string
  refunded: boolean
}

export interface Pack {
  id: string
  credits: number
  price: string
}

export interface Plan extends Pack {
  title: string
  period: string
  providers: string[]
}

export interface Offers {
  providers: string[]
  packs: Pack[]
  plans: Plan[]
  my_plan: { plan: string; title: string; status: string; period_end: string | null; ends_at_period_end: boolean } | null
}

export const getBilling = (signal?: AbortSignal) => request<Billing>('/api/billing', { signal })
export const getEntries = (before: number | null, signal?: AbortSignal) =>
  request<{ entries: Entry[]; next_before: number | null }>(`/api/billing/entries?limit=20${before ? `&before=${before}` : ''}`, { signal })
export const getReceipts = (signal?: AbortSignal) => request<Receipt[]>('/api/billing/receipts', { signal })
export const receiptAddress = (payment: string) => `/api/billing/receipts/${payment}`
export const getOffers = (signal?: AbortSignal) => request<Offers>('/api/billing/offers', { signal })
export const buy = (provider: string, what: { pack: string } | { plan: string }) =>
  request<{ url: string }>('/api/billing/buy', { method: 'POST', json: { provider, ...what } })
export const endPlan = () => request<Offers>('/api/billing/plan/end', { method: 'POST' })

// --- what customers pay to the company ---

export interface Accounts {
  accounts: { provider: string; account: string }[]
  can_connect: string[]
}

export interface CustomerPayment {
  id: string
  status: 'pending' | 'paid' | 'failed' | 'refunded'
  amount: string
  created_at: string
  paid_at: string | null
  request_id: string | null
  project_id: string | null
  link: string | null
}

export const getAccounts = (signal?: AbortSignal) => request<Accounts>('/api/payment-accounts', { signal })
export const startConnecting = () =>
  request<{ url: string }>('/api/payment-accounts/stripe/start', { method: 'POST' })
export const finishConnecting = (code: string, state: string) =>
  request<Accounts>('/api/payment-accounts/stripe', { method: 'POST', json: { code, state } })
export const disconnect = (provider: string) =>
  request<Accounts>(`/api/payment-accounts/${provider}`, { method: 'DELETE' })
export const getCustomerPayments = (signal?: AbortSignal) =>
  request<CustomerPayment[]>('/api/customer-payments', { signal })
export const askForMoney = (project: string, body: { amount_minor: number; currency: string; email: string }) =>
  request<CustomerPayment>(`/api/projects/${project}/payment-link`, { method: 'POST', json: body })
export const withdraw = (id: string) => request<void>(`/api/customer-payments/${id}`, { method: 'DELETE' })

export const PROVIDERS: Record<string, string> = { stripe: 'Stripe', razorpay: 'Razorpay' }
