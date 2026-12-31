/** Starts and stops the servers the browser tests use. */
import { spawn } from 'node:child_process'
import { createServer as createNetServer } from 'node:net'
import path from 'node:path'
import { preview } from 'vite'
import { passOn } from '../proxy.ts'

const root = path.resolve(import.meta.dirname, '..')
const python = path.resolve(
  root,
  '../roofmetry_API/.venv',
  process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python',
)

export interface Running {
  url: string
  stop: () => Promise<void>
}

export function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const probe = createNetServer()
    probe.once('error', reject)
    probe.listen(0, '127.0.0.1', () => {
      const address = probe.address()
      probe.close(() =>
        typeof address === 'object' && address ? resolve(address.port) : reject(new Error('port')),
      )
    })
  })
}

/** The real backend on a temporary database. Resolves once it answers. */
export function startBackend(port: number, env: Record<string, string> = {}): Promise<Running> {
  return new Promise((resolve, reject) => {
    const child = spawn(python, [path.join(root, 'e2e/server.py'), String(port)], {
      stdio: ['pipe', 'pipe', 'pipe'],
      env: { ...process.env, ...env },
    })
    let log = ''
    const ended = new Promise<void>((done) => child.once('exit', () => done()))
    child.stderr.on('data', (chunk: Buffer) => (log += chunk.toString()))
    child.stdout.on('data', (chunk: Buffer) => {
      if (!chunk.toString().includes('READY')) return
      resolve({
        url: `http://127.0.0.1:${port}`,
        stop: async () => {
          child.stdin.end()
          await ended
        },
      })
    })
    child.once('error', reject)
    void ended.then(() => reject(new Error(`The test backend ended early.\n${log}`)))
  })
}

/** The built UI, passing /api and the request pages on to the given backend. */
export async function startUi(apiPort: number): Promise<Running> {
  const port = await freePort()
  const server = await preview({
    root,
    logLevel: 'silent',
    preview: {
      port,
      strictPort: true,
      host: '127.0.0.1',
      proxy: { '/api': passOn(`http://127.0.0.1:${apiPort}`), '/r/': passOn(`http://127.0.0.1:${apiPort}`) },
    },
  })
  return { url: `http://127.0.0.1:${port}`, stop: () => server.close() }
}

/** The test backend on a second port, so that a test can stop it without disturbing others. */
export async function startSecondBackend(port: number): Promise<Running> {
  const control = `${process.env.API_URL}/test/servers/${port}`
  const call = async (method: string) => {
    const answer = await fetch(control, { method })
    if (!answer.ok) throw new Error(`${method} ${control}: ${answer.status}`)
  }
  await call('POST')
  return { url: `http://127.0.0.1:${port}`, stop: () => call('DELETE') }
}
