import { build } from 'vite'
import path from 'node:path'
import { freePort, startBackend, startUi } from './servers.ts'

export default async function globalSetup() {
  const port = await freePort()
  const [, backend] = await Promise.all([
    build({ root: path.resolve(import.meta.dirname, '..'), logLevel: 'warn' }),
    startBackend(port),
  ])
  const ui = await startUi(port)
  process.env.UI_URL = ui.url
  process.env.API_URL = backend.url
  // The first request to a new server is much slower than the others; no test should wait for it.
  await fetch(`${backend.url}/api/auth/signup`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ company_name: 'First', email: 'first@example.com', password: 'correct horse battery' }),
  })
  return async () => {
    await ui.stop()
    await backend.stop()
  }
}
