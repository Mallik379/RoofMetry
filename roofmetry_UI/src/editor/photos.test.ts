import { expect, test } from 'vitest'
import type { ImageChoice } from '../api/projects.ts'
import { isClearest, isLastChoice, isRough, pixelSize, reasonsOf, takenOf, visibleOf } from './photos.ts'

const photo = (part: Partial<ImageChoice>) => ({ rating: {}, ...part }) as ImageChoice

test('month and year of a photo', () => {
  const taken = (a: string | null, b: string | null) => takenOf(photo({ captured_from: a, captured_to: b }))
  expect(taken('2025-04-01', '2025-04-20')).toBe('April 2025')
  expect(taken('2025-01-01', '2025-12-31')).toBe('2025')
  expect(taken('2023-11-01', '2024-02-01')).toBe('2023 to 2024')
  expect(taken(null, null)).toBe('Date not known')
})

test('reasons and the visible border in words', () => {
  const good = photo({ rating: { border_visible: 0.938, reasons: [] } })
  const poor = photo({ rating: { border_visible: 0.5, reasons: ['trees_over_roof', 'from_later'] } })
  expect(visibleOf(good)).toBe('94% of the roof border is visible')
  expect(visibleOf(photo({}))).toBeNull()
  const rough = photo({ rating: { reasons: ['rough'] } })
  expect(reasonsOf(rough)).toEqual(['A blurry national photo, for a rough estimate only'])
  expect([isRough(rough), isRough(good)]).toEqual([true, false])
  const last = photo({ rating: { reasons: ['rough', 'no_better_here'] } })
  expect(reasonsOf(last)).toEqual(reasonsOf(rough))
  expect([isLastChoice(last), isLastChoice(rough)]).toEqual([true, false])
  expect(reasonsOf(poor)).toEqual(['Trees over part of the roof'])
  expect([isClearest(good, [good, poor]), isClearest(poor, [good, poor])]).toEqual([true, false])
})

test('the size of a pixel', () => {
  expect(pixelSize(0.15)).toBe('15 cm (6 in)')
  expect(pixelSize(0.0254)).toBe('2.5 cm (1.0 in)')
})
