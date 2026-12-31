import { expect, test } from 'vitest'
import type { JobBuilding } from '../api/jobs.ts'
import { checkNames, nextBuilding, nextName, reportWords, stateWords } from './jobs.ts'

const building = (label: string, state: JobBuilding['state'], more: Partial<JobBuilding> = {}): JobBuilding => ({
  project_id: label, label, state, note: null, area_m2: null, draft_area_m2: null, left_to_do: 0,
  shape: [[[0, 0], [1, 0], [1, 1]]], ...more,
})

test('new buildings get the first free number', () => {
  expect(nextName([])).toBe('Building 1')
  expect(nextName(['building 1', 'Garage', 'Building 3'])).toBe('Building 2')
})

test('names must be there and differ, also from those of the job', () => {
  expect(checkNames(['A', ' ', 'b', 'B '])).toEqual([
    null, 'Give this building a name.', 'Another building has this name.', 'Another building has this name.',
  ])
  expect(checkNames(['Garage'], ['garage'])).toEqual(['Another building has this name.'])
})

test('the state says what is left to do', () => {
  expect(stateWords(building('A', 'open', { left_to_do: 1 }))).toBe('1 thing to settle')
  expect(stateWords(building('A', 'open', { shape: [], left_to_do: 1 }))).toBe('Draw by hand')
  expect(stateWords(building('A', 'open'))).toBe('Ready to confirm')
  expect(stateWords(building('A', 'failed', { shape: [] }))).toBe('Not prepared')
})

test('the report names what is missing', () => {
  const done = building('A', 'confirmed')
  expect(reportWords([done, building('B', 'open'), building('C', 'failed')])).toContain('names B and C as missing')
  expect(reportWords([building('B', 'open')])).toContain('Confirm at least one')
  expect(reportWords([done])).toBe('All buildings are confirmed.')
})

test('the next building is one that needs work, and after the last comes the first', () => {
  const items = [building('A', 'open'), building('B', 'confirmed'), building('C', 'preparing'), building('D', 'changed')]
  expect(nextBuilding({ items }, 'A')?.label).toBe('D')
  expect(nextBuilding({ items }, 'D')?.label).toBe('A')
  expect(nextBuilding({ items: [building('A', 'open'), building('B', 'confirmed')] }, 'A')).toBeNull()
})
