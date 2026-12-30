import { expect, test } from 'vitest'
import type { Activity } from '../api/team.ts'
import { activityWords } from './activity.ts'

const entry = (action: string, target = '', detail = {}): Activity => ({
  id: 1, actor: 'sam@example.com', action, target, detail, created_at: '2026-12-30T10:00:00Z',
})

test('an entry reads as a plain sentence', () => {
  expect(activityWords(entry('measurement_confirmed', 'Lot 7'))).toBe('confirmed Lot 7')
  expect(activityWords(entry('role_changed', 'jo@example.com', { before: 'staff', after: 'manager' }))).toBe(
    'changed jo@example.com from staff to manager',
  )
  expect(activityWords(entry('report_made', 'Lot 7', { version: 2 }))).toBe('made report 2 of Lot 7')
})

test('a kind this page does not know is still shown', () => {
  expect(activityWords(entry('key_created', 'Website'))).toBe('key created Website')
  expect(activityWords(entry('data_exported'))).toBe('data exported')
})
