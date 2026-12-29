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
  return async () => {
    await ui.stop()
    await backend.stop()
  }
}
