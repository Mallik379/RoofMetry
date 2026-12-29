import { requestOnce } from '../api/client.ts'

export interface Me {
  user: { id: string; email: string; role: string }
  company: { id: string; name: string }
}

export const getMe = (signal?: AbortSignal) => requestOnce<Me>('/api/auth/me', { signal })

export const signIn = (email: string, password: string) =>
  requestOnce<Me>('/api/auth/login', { method: 'POST', json: { email, password } })

export const signUp = (company_name: string, email: string, password: string) =>
  requestOnce<Me>('/api/auth/signup', { method: 'POST', json: { company_name, email, password } })

export const signOut = () => requestOnce<void>('/api/auth/logout', { method: 'POST' })
