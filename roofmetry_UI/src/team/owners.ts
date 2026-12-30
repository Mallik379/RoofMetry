import type { Member, TeamRole } from '../api/team.ts'
import type { Role } from '../roles.ts'

/** The only owner who can still sign in: the company would be left without one. */
export const isLastOwner = (member: Member, members: Member[]) =>
  member.role === 'owner' &&
  !members.some((m) => m.role === 'owner' && !m.disabled && m.user_id !== member.user_id)

/** Only an owner can add, change or remove an owner. */
export const rolesToGive = (mine: Role): TeamRole[] =>
  mine === 'owner' ? ['staff', 'manager', 'owner'] : ['staff', 'manager']
