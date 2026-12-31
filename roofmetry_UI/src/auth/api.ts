import { request, requestOnce } from '../api/client.ts'
import type { Role } from '../roles.ts'

export interface Me {
  user: { id: string; email: string; role: Role; platform_staff: boolean }
  company: { id: string; name: string }
}

export interface CompanyRow {
  id: string
  name: string
  role: Role
  current: boolean
}

export interface Account {
  email: string
  two_step: boolean
  recovery_codes_left: number
}

export interface InviteSeen {
  company: string
  email: string
  role: Role
  /** True: join with the password of that account. False: choose a new one. */
  has_account: boolean
}

/** Counted like the server does: in characters, not in UTF-16 halves. */
export const MIN_PASSWORD = 12
export const isTooShort = (password: string) => [...password].length < MIN_PASSWORD

const auth = (path: string) => `/api/auth/${path}`

export const getMe = (signal?: AbortSignal) => requestOnce<Me>(auth('me'), { signal })

/** `code` is the second step: from the authenticator app, or a recovery code. */
export const signIn = (email: string, password: string, code?: string) =>
  requestOnce<Me>(auth('login'), { method: 'POST', json: { email, password, code } })

export const signUp = (company_name: string, email: string, password: string) =>
  requestOnce<Me>(auth('signup'), { method: 'POST', json: { company_name, email, password } })

export const signOut = () => requestOnce<void>(auth('logout'), { method: 'POST' })

export const signOutEverywhere = () => requestOnce<void>(auth('logout-everywhere'), { method: 'POST' })

export const askForReset = (email: string) =>
  requestOnce<{ message: string }>(auth('forgot'), { method: 'POST', json: { email } })

export const resetPassword = (token: string, password: string) =>
  requestOnce<void>(auth('reset'), { method: 'POST', json: { token, password } })

// --- invites and companies ---

export const openInvite = (token: string, signal?: AbortSignal) =>
  requestOnce<InviteSeen>('/api/invites/open', { method: 'POST', json: { token }, signal })

export const acceptInvite = (token: string, password: string, code?: string) =>
  requestOnce<Me>('/api/invites/accept', { method: 'POST', json: { token, password, code } })

/** `current` only says for which company the answer is meant; the server knows it itself. */
export const getCompanies = (_current: string, signal?: AbortSignal) =>
  request<CompanyRow[]>('/api/companies', { signal })

/** Not repeated after a new sign-in, which may have ended up in this company already. */
export const switchCompany = (company_id: string) =>
  requestOnce<Me>('/api/session/company', { method: 'POST', json: { company_id } })

// --- the own account ---

export const getAccount = (signal?: AbortSignal) => request<Account>(auth('account'), { signal })

export const changePassword = (old_password: string, new_password: string) =>
  request<void>(auth('password'), { method: 'POST', json: { old_password, new_password } })

export const startTwoStep = (password: string) =>
  request<{ secret: string; link: string }>(auth('two-step/start'), { method: 'POST', json: { password } })

export const turnTwoStepOn = (code: string) =>
  request<{ recovery_codes: string[] }>(auth('two-step/on'), { method: 'POST', json: { code } })

export const turnTwoStepOff = (password: string, code: string) =>
  request<void>(auth('two-step/off'), { method: 'POST', json: { password, code } })

export const newRecoveryCodes = (password: string, code: string) =>
  request<{ recovery_codes: string[] }>(auth('two-step/recovery-codes'), {
    method: 'POST',
    json: { password, code },
  })
