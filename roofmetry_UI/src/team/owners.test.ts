import { expect, test } from 'vitest'
import type { Member } from '../api/team.ts'
import { isLastOwner } from './owners.ts'

const member = (user_id: string, role: Member['role'], disabled = false): Member => ({
  user_id, role, disabled, email: `${user_id}@example.com`, member_since: '', last_sign_in: null,
})

test('the last owner is the one nobody could stand in for', () => {
  const sam = member('sam', 'owner')
  expect(isLastOwner(sam, [sam, member('kim', 'manager')])).toBe(true)
  expect(isLastOwner(sam, [sam, member('kim', 'owner')])).toBe(false)
  // Somebody who is switched off cannot act as an owner.
  expect(isLastOwner(sam, [sam, member('kim', 'owner', true)])).toBe(true)
  expect(isLastOwner(member('kim', 'manager'), [sam])).toBe(false)
})
