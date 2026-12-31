import { request } from './client.ts'

export interface BroughtCompany {
  id: string
  name: string
  since: string
  measurements: number
  measurements_30_days: number
}

export type ShareState = 'due' | 'settled' | 'reversed' | 'owed_back'

export interface Partner {
  share_percent: number
  companies: BroughtCompany[]
  totals: { state: ShareState; currency: string; amount: string }[]
}

export interface Commission {
  day: string
  /** Null when the company was closed. */
  company: string | null
  amount: string
  state: ShareState
}

export const getPartner = (signal?: AbortSignal) => request<Partner>('/api/partner', { signal })
export const getCommissions = (signal?: AbortSignal) => request<Commission[]>('/api/partner/commissions', { signal })
export const addCompany = (company_name: string, owner_email: string) =>
  request<BroughtCompany>('/api/partner/companies', { method: 'POST', json: { company_name, owner_email } })
