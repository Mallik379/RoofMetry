import { request } from './client.ts'

export interface Materials {
  bundles_per_square: number
  underlayment_sqft_per_roll: number
  cap_ft_per_bundle: number
  starter_ft_per_bundle: number
  ice_water_ft_per_roll: number
  drip_edge_ft_per_piece: number
}

export interface Company {
  id: string
  name: string
  brand_colour: string
  contact: string
  /** Changes with every new logo; null without one. */
  logo_tag: string | null
  materials: Materials
}

export const getCompany = (signal?: AbortSignal) => request<Company>('/api/company', { signal })

export const saveCompany = (company: Omit<Company, 'id' | 'logo_tag'>) =>
  request<Company>('/api/company', { method: 'PUT', json: company })

export function putLogo(file: File) {
  const form = new FormData()
  form.append('file', file)
  return request<Company>('/api/company/logo', { method: 'PUT', form })
}

export const removeLogo = () => request<void>('/api/company/logo', { method: 'DELETE' })

export const logoAddress = (tag: string) => `/api/company/logo?v=${tag}`
