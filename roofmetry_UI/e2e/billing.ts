import type { APIRequestContext } from '@playwright/test'
import { freePort, startBackend, startUi } from './servers.ts'

/** What the platform does on its command line. */
export async function operator(...words: string[]) {
  const answer = await fetch(`${process.env.API_URL}/test/operator`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(words),
  })
  if (!answer.ok) throw new Error(await answer.text())
  return answer.text()
}

/** Its own server, for settings that count for everybody on it. Until the returned function
 * is called, this worker's tests use it. */
export async function ownServer(env: Record<string, string>) {
  const usual = { UI_URL: process.env.UI_URL, API_URL: process.env.API_URL }
  const port = await freePort()
  const backend = await startBackend(port, env)
  const ui = await startUi(port)
  Object.assign(process.env, { UI_URL: ui.url, API_URL: backend.url })
  return async () => {
    Object.assign(process.env, usual)
    await ui.stop()
    await backend.stop()
  }
}

/** Its own server with billing on, and credits for sale. */
export async function billingOn() {
  const usual = await ownServer({ BILLING_ENABLED: 'true', SELLER: 'Roof Software Ltd | 1 Main St' })
  await operator('price', 'roof', '1')
  await operator('price', 'commercial', '3')
  await operator('price', 'drawing', '2')
  await operator('pack', 'small', '--credits', '10', '--currency', 'USD', '--amount', '4900', '--active', 'yes')
  return usual
}

export async function companyOf(request: APIRequestContext) {
  const me = (await (await request.get(`${process.env.UI_URL}/api/auth/me`)).json()) as { company: { id: string } }
  return me.company.id
}
