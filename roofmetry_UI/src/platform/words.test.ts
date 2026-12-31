import { expect, test } from 'vitest'
import { checkName, every, factWords, isPayment, stillWaiting } from './words.ts'

test('names of checks in plain words, and unknown ones as they are', () => {
  expect(checkName('photos:njogis-ortho')).toBe('New Jersey, photos')
  expect(checkName('photos:new-one')).toBe('new-one, photos')
  expect(checkName('jobs')).toBe('Preparing projects')
  expect(checkName('something')).toBe('something')
  expect(checkName('payment:123')).toBe('A payment')
  expect(isPayment('photos:x')).toBe(false)
})

test('times and facts', () => {
  expect([10, 60, 360, 1440].map(every)).toEqual(['Every 10 minutes', 'Every hour', 'Every 6 hours', 'Every day'])
  expect(factWords({ amount_minor: 0, ref: null, on: false })).toEqual([['amount minor', '0'], ['on', 'false']])
})

test('a check waits until its result is a new one', () => {
  const check = (name: string, at: string | null) => ({
    name, every_minutes: 1, next_run: '', failures: 0, last: at ? { at, state: 'ok' as const, says: '' } : null,
  })
  const checks = [check('a', '1'), check('b', '2'), check('c', null), check('d', '1')]
  expect(stillWaiting({ a: '1', b: '1', c: null }, checks)).toEqual(['a', 'c'])
})
