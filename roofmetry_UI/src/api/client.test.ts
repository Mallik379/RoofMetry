import { afterEach, expect, test, vi } from 'vitest'
import { ApiError, errorFrom, request } from './client.ts'

afterEach(() => vi.unstubAllGlobals())

const answer = (status: number, body: string | null) =>
  vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status })))

test('the server message and its extra facts reach the screen', async () => {
  answer(409, '{"code":"not_ready","message":"Set a pitch.","blockers":[1]}')
  const error = await request('/api/x').catch((e: unknown) => e)
  expect(error).toBeInstanceOf(ApiError)
  expect(error).toMatchObject({
    status: 409,
    code: 'not_ready',
    message: 'Set a pitch.',
    details: { blockers: [1] },
    unreachable: false,
  })
})

test('no answer at all is "server_unreachable"', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))))
  await expect(request('/api/x')).rejects.toMatchObject({ code: 'server_unreachable' })
})

test('a 5xx from the proxy means the backend is unreachable; our own 500 does not', () => {
  expect(errorFrom(502, '<html>').unreachable).toBe(true)
  expect(errorFrom(500, '').unreachable).toBe(true)
  expect(errorFrom(500, '{"code":"internal_error","message":"Oops."}').unreachable).toBe(false)
  expect(errorFrom(503, '{"code":"database_down","message":"Later."}').unreachable).toBe(true)
})

test('an empty 204 is fine', async () => {
  answer(204, null)
  await expect(request('/api/x', { method: 'DELETE' })).resolves.toBeUndefined()
})
