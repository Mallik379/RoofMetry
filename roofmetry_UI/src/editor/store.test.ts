import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { ApiError, unreachable } from '../api/client.ts'
import { EditorStore, isStoredForm, type Saved, type Version } from './store.ts'
import { EMPTY_OUTLINE, type Outline } from './types.ts'

beforeEach(() => void vi.useFakeTimers())
afterEach(() => void vi.useRealTimers())

const waste = (waste_pct: number) => (o: Outline) => ({ ...o, waste_pct })
const start: Version = { outline: EMPTY_OUTLINE, revision: 0, result: null, status: 'draft' }

function setUp() {
  let stored: Version = start
  const save = vi.fn(async (revision: number, outline: Outline): Promise<Saved> => {
    if (revision !== stored.revision) throw new ApiError(409, 'revision_conflict', 'Changed.')
    stored = { outline: structuredClone(outline), revision: revision + 1, result: null, status: 'draft' }
    return stored
  })
  const load = vi.fn(async () => stored)
  const store = new EditorStore(start, { save, load })
  return { store, save, load, stored: () => stored, elsewhere: (v: Version) => (stored = v) }
}

test('saves once, 500 ms after the last change', async () => {
  const { store, save, stored } = setUp()
  store.change(waste(11))
  await vi.advanceTimersByTimeAsync(400)
  store.change(waste(12))
  await vi.advanceTimersByTimeAsync(499)
  expect(save).not.toHaveBeenCalled()
  expect(store.get().save).toBe('waiting')
  await vi.advanceTimersByTimeAsync(1)
  expect(save).toHaveBeenCalledTimes(1)
  expect(stored().outline.waste_pct).toBe(12)
  expect(store.get()).toMatchObject({ save: 'saved', revision: 1 })
  expect(store.unsaved).toBe(false)
})

test('one request at a time; a change during a save is saved after it', async () => {
  const { store, save, stored } = setUp()
  const real = save.getMockImplementation()!
  let running = 0
  save.mockImplementation(async (r, o) => {
    expect(++running).toBe(1)
    await new Promise((done) => setTimeout(done, 2000))
    running--
    return real(r, o)
  })
  store.change(waste(11))
  await vi.advanceTimersByTimeAsync(600)
  store.change(waste(12))
  expect(store.get().save).toBe('saving')
  await vi.advanceTimersByTimeAsync(5000)
  expect(save).toHaveBeenCalledTimes(2)
  expect(stored()).toMatchObject({ revision: 2, outline: { waste_pct: 12 } })
})

test('a failed request loses nothing and is tried again', async () => {
  const { store, save, stored } = setUp()
  save.mockRejectedValueOnce(unreachable()).mockRejectedValueOnce(unreachable())
  store.change(waste(15))
  await vi.advanceTimersByTimeAsync(500)
  expect(store.get().save).toBe('retrying')
  expect(store.unsaved).toBe(true)
  await vi.advanceTimersByTimeAsync(3000)
  expect(store.get().save).toBe('saved')
  expect(stored().outline.waste_pct).toBe(15)
})

test('an answer that got lost is not mistaken for a change in another tab', async () => {
  const { store, save } = setUp()
  const real = save.getMockImplementation()!
  save.mockImplementationOnce(async (r, o) => {
    await real(r, o)
    throw unreachable()
  })
  store.change(waste(15))
  const drawn = store.get().outline
  await vi.advanceTimersByTimeAsync(2000)
  expect(store.get()).toMatchObject({ save: 'saved', revision: 1 })
  expect(store.get().outline).toBe(drawn)
})

test('a change in another tab stops saving until the newer version is loaded', async () => {
  const { store, save, elsewhere } = setUp()
  elsewhere({ ...start, revision: 1, outline: waste(30)(EMPTY_OUTLINE) })
  store.change(waste(15))
  await vi.advanceTimersByTimeAsync(500)
  expect(store.get().save).toBe('conflict')
  store.change(waste(16))
  await vi.advanceTimersByTimeAsync(20_000)
  expect(save).toHaveBeenCalledTimes(1)
  expect(store.get().outline.waste_pct).toBe(16)
  await store.loadNewer()
  expect(store.get()).toMatchObject({ save: 'saved', revision: 1, outline: { waste_pct: 30 } })
  store.change(waste(31))
  await vi.advanceTimersByTimeAsync(500)
  expect(store.get()).toMatchObject({ save: 'saved', revision: 2 })
})

test('a drawing the server refuses is kept, and the next change is tried', async () => {
  const { store, save } = setUp()
  save.mockRejectedValueOnce(new ApiError(422, 'invalid_outline', 'Too many corners.'))
  store.change(waste(15))
  await vi.advanceTimersByTimeAsync(20_000)
  expect(save).toHaveBeenCalledTimes(1)
  expect(store.get()).toMatchObject({ save: 'refused', message: 'Too many corners.' })
  store.undo()
  store.change(waste(12))
  await vi.advanceTimersByTimeAsync(500)
  expect(store.get().save).toBe('saved')
})

test('undo and redo go at least 50 steps; a drag is one step', async () => {
  const { store, stored } = setUp()
  for (let i = 1; i <= 60; i++) store.change(waste(i))
  for (let i = 0; i < 5; i++) store.change(waste(70 + i), 'drag c1')
  store.endMerge()
  store.change(waste(80), 'drag c1')
  store.undo()
  expect(store.get().outline.waste_pct).toBe(74)
  store.undo()
  expect(store.get().outline.waste_pct).toBe(60)
  for (let i = 0; i < 60; i++) store.undo()
  expect(store.get()).toMatchObject({ outline: { waste_pct: 10 }, canUndo: false, canRedo: true })
  for (let i = 0; i < 55; i++) store.redo()
  expect(store.get().outline.waste_pct).toBe(55)
  await vi.advanceTimersByTimeAsync(500)
  expect(stored().outline.waste_pct).toBe(55)
  store.change(waste(99))
  expect(store.get().canRedo).toBe(false)
})

test('the stored form may lack notes of edges that are gone, nothing else', () => {
  const sent = { ...EMPTY_OUTLINE, edge_notes: { 'a|b': { type: null, review: 'estimated' as const } } }
  expect(isStoredForm(sent, EMPTY_OUTLINE)).toBe(true)
  expect(isStoredForm(EMPTY_OUTLINE, sent)).toBe(false)
  expect(isStoredForm(sent, { ...EMPTY_OUTLINE, waste_pct: 11 })).toBe(false)
})

test('confirming saves first, confirms that revision, and any change is a draft again', async () => {
  const { store } = setUp()
  store.change(waste(11))
  const send = vi.fn(async (revision: number) => revision)
  expect(await store.confirm(send)).toBe(1)
  expect(store.get().status).toBe('confirmed')
  store.change(waste(12))
  await vi.advanceTimersByTimeAsync(600)
  expect(store.get()).toMatchObject({ status: 'draft', revision: 2 })
})

test('a change made while confirming is not called confirmed', async () => {
  const { store } = setUp()
  await store.confirm(async () => store.change(waste(12)))
  expect(store.get().status).toBe('draft')
})

test('confirming a drawing that changed elsewhere asks the person', async () => {
  const { store } = setUp()
  const refuse = async () => {
    throw new ApiError(409, 'revision_conflict', 'Changed.')
  }
  expect(await store.confirm(refuse)).toBeNull()
  expect(store.get().save).toBe('conflict')
})

test('nothing is confirmed while the last change cannot be saved', async () => {
  const { store, save } = setUp()
  save.mockRejectedValue(unreachable())
  store.change(waste(11))
  const send = vi.fn(async () => 1)
  expect(await store.confirm(send)).toBeNull()
  expect(send).not.toHaveBeenCalled()
  store.close()
})
