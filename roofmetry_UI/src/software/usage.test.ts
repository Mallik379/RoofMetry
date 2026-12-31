import { expect, test } from 'vitest'
import { everyDay } from './usage.ts'

test('days without a call are there with 0', () => {
  const days = everyDay([{ day: '2026-12-29', calls: 4 }], 3, new Date('2026-12-31T08:00:00Z'))
  expect(days).toEqual([
    { day: '2026-12-29', calls: 4 }, { day: '2026-12-30', calls: 0 }, { day: '2026-12-31', calls: 0 },
  ])
})

test('a server that is a day ahead still shows its newest day', () => {
  const days = everyDay([{ day: '2027-01-01', calls: 2 }], 2, new Date('2026-12-31T23:30:00Z'))
  expect(days.at(-1)).toEqual({ day: '2027-01-01', calls: 2 })
})
