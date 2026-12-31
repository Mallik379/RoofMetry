/** What a person may do in a company. The server decides; this only keeps screens from
 * offering what it would refuse. */
export type Role = 'owner' | 'manager' | 'staff' | 'customer' | 'partner'

export const TEAM: readonly Role[] = ['owner', 'manager', 'staff']
export const MANAGERS: readonly Role[] = ['owner', 'manager']
export const OWNERS: readonly Role[] = ['owner']
export const CUSTOMERS: readonly Role[] = ['customer']
export const PARTNERS: readonly Role[] = ['partner']
export const EVERYONE: readonly Role[] = [...TEAM, 'customer', 'partner']

export const ROLE_NAMES: Record<Role, string> = {
  owner: 'Owner',
  manager: 'Manager',
  staff: 'Staff',
  customer: 'Customer',
  partner: 'Partner',
}

/** The first page after signing in. */
export const homeOf = (role: Role) =>
  TEAM.includes(role) ? '/projects' : role === 'customer' ? '/my-requests' : '/partner'
