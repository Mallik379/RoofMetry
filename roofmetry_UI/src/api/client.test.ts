import { afterEach, expect, test, vi } from 'vitest'
import { ApiError, errorFrom, onSessionEnded, request } from './client.ts'

afterEach(() => {
  vi.unstubAllGlobals()
  onSessionEnded(null)
})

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

const ended = () => new Response('{"code":"not_signed_in","message":"Sign in."}', { status: 401 })

test('after signing in again the same request is sent anew', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(ended()).mockResolvedValueOnce(new Response('{"n":1}'))
  vi.stubGlobal('fetch', fetch)
  const again = vi.fn(async () => {})
  onSessionEnded(again)
  const body = { revision: 3 }
  await expect(request('/api/x', { method: 'PUT', json: body })).resolves.toEqual({ n: 1 })
  expect(again).toHaveBeenCalledTimes(1)
  expect(fetch.mock.calls[1]).toEqual(fetch.mock.calls[0])
})

test('nobody signed in: the refusal reaches the screen', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => ended()))
  await expect(request('/api/x')).rejects.toMatchObject({ code: 'not_signed_in' })
})
