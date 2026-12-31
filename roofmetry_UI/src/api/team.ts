import type { Role } from '../roles.ts'
import { request } from './client.ts'

export type TeamRole = Extract<Role, 'owner' | 'manager' | 'staff'>

export interface Member {
  user_id: string
  email: string
  role: TeamRole
  member_since: string
  last_sign_in: string | null
  disabled: boolean
}

export interface Invite {
  id: string
  email: string
  role: TeamRole
  expires_at: string
  created_at: string
}

export interface Team {
  members: Member[]
  invites: Invite[]
}

export interface Activity {
  id: number
  actor: string
  action: string
  target: string
  detail: Record<string, unknown>
  created_at: string
}

export const getTeam = (signal?: AbortSignal) => request<Team>('/api/team', { signal })

export const changeRole = (user: string, role: TeamRole) =>
  request<Team>(`/api/team/${user}`, { method: 'PUT', json: { role } })

export const removeMember = (user: string) =>
  request<void>(`/api/team/${user}`, { method: 'DELETE' })

export const invite = (email: string, role: TeamRole) =>
  request<Invite>('/api/team/invites', { method: 'POST', json: { email, role } })

export const withdrawInvite = (id: string) =>
  request<void>(`/api/team/invites/${id}`, { method: 'DELETE' })

export function getActivity(
  filter: { action: string; actor: string; before?: number },
  signal?: AbortSignal,
) {
  const query = new URLSearchParams({ limit: '20' })
  if (filter.action) query.set('action', filter.action)
  if (filter.actor) query.set('actor', filter.actor)
  if (filter.before) query.set('before', String(filter.before))
  return request<{ entries: Activity[]; next_before: number | null }>(`/api/audit?${query}`, { signal })
}
