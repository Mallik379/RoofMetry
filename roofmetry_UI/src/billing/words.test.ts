import { expect, test } from 'vitest'
import type { Entry } from '../api/billing.ts'
import { credits, movement, newestPurchase, signed } from './words.ts'

const entry = (more: Partial<Entry>): Entry => ({
  id: 1, delta: -1, reason: 'measurement', created_at: '', product: 'roof', project_id: null, project_name: null, ...more,
})

test('movements in words', () => {
  expect(movement(entry({ project_name: 'Miller house' }))).toEqual(['Miller house', 'Roof, first confirmation'])
  expect(movement(entry({}))[0]).toBe('A deleted project')
  expect([signed(25), signed(-1)]).toEqual(['+25', '−1'])
  expect([credits(1), credits(1200)]).toEqual(['1 credit', '1,200 credits'])
})

test('only a purchase counts as a payment that arrived', () => {
  expect(newestPurchase([entry({ id: 9 }), entry({ id: 7, reason: 'purchase' }), entry({ id: 8, reason: 'grant' })])).toBe(7)
  expect(newestPurchase([])).toBe(0)
})
