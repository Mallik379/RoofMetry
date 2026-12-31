import { expect, test } from 'vitest'
import { age, mayBePhoto } from './words.ts'

test('the age of a request', () => {
  const now = new Date(2026, 11, 31, 14, 0)
  const ago = (minutes: number) => age(new Date(now.getTime() - minutes * 60_000).toISOString(), now)
  expect([0, 12, 60, 125].map(ago)).toEqual(['Just now', '12 min ago', '1 hour ago', '2 hours ago'])
  expect(ago(7 * 60)).toBe('Today, 07:00')
  expect(ago(24 * 60)).toBe('Yesterday')
})

test('only pictures can be photos', () => {
  expect(['a.png', 'a.PDF', 'a.dxf', null].map(mayBePhoto)).toEqual([true, false, false, false])
})
