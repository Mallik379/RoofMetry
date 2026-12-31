/** Customers of a company, over the API, as the public form does it. */
import type { APIRequestContext, Page } from '@playwright/test'
import { GABLE } from './editor.ts'
import { expect } from './test.ts'

const url = (path: string) => `${process.env.UI_URL}${path}`

export const ORDERING = {
  products: ['roof', 'gutter', 'fascia', 'drawing'], currency: 'USD',
  prices: { roof: 3000, gutter: 1500, fascia: 1200, drawing: 2500 },
  customer_payment: false, customer_reports: true, auto_prepare: false, auto_confirm: false, notify_email: '',
}

/** Opens the request page of the signed-in company and returns its key and address. */
export async function requestPage(owner: APIRequestContext, ordering: object = {}) {
  const set = await owner.put(url('/api/ordering'), { data: { ...ORDERING, ...ordering } })
  if (!set.ok()) throw new Error(await set.text())
  const { page } = (await (await owner.get(url('/api/websites'))).json()) as { page: { slug: string } }
  const html = await (await owner.get(url(`/r/${page.slug}`))).text()
  return { slug: page.slug, key: /data-key="([^"]+)"/.exec(html)![1]! }
}

export const PLACE = { label: '12 E Sample St, Lexington, KY 40507', match: 'exact', lon: -84.5, lat: 38.05 }

export async function sendRequest(
  visitor: APIRequestContext, key: string, change: object = {}, file?: { name: string; buffer: Buffer },
): Promise<string> {
  const data = {
    products: ['roof'], contact_name: 'Dana Whitlock', contact_email: 'dana@example.com',
    contact_phone: '555 0177', note: 'The tree at the back covers part of the roof.', consent: true,
    ...(file ? {} : { place: PLACE, building: { building_id: 'home' } }), ...change,
  }
  const answer = await visitor.post(url(`/api/public/${key}/requests`), {
    multipart: {
      data: JSON.stringify(data),
      ...(file && { file: { name: file.name, mimeType: 'application/octet-stream', buffer: file.buffer } }),
    },
  })
  expect(answer.status(), await answer.text()).toBe(201)
  return ((await answer.json()) as { follow_url: string }).follow_url
}

/** Part of the address of a follow link that this test server knows. */
export const pathOf = (link: string) => new URL(link).pathname + new URL(link).hash

const LOW: Record<string, string[]> = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] }

/** The company starts the newest request and confirms a roof for it. It must have a file. */
export async function finishRequest(owner: APIRequestContext): Promise<string> {
  const { requests } = (await (await owner.get(url('/api/requests?limit=1'))).json()) as { requests: { id: string }[] }
  const started = await owner.post(url(`/api/requests/${requests[0]!.id}/start`), { data: {} })
  expect(started.status(), await started.text()).toBe(201)
  const { id } = (await started.json()) as { id: string }
  await confirmRoof(owner, id)
  return id
}

export async function confirmRoof(owner: APIRequestContext, id: string) {
  const outline = {
    ...GABLE,
    sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: LOW[s.id] })),
    edge_notes: { 'c5|c6': { type: null, review: 'estimated' } },
  }
  const saved = await owner.put(url(`/api/projects/${id}/outline`), { data: { revision: 0, outline } })
  expect(saved.status(), await saved.text()).toBe(200)
  const done = await owner.post(url(`/api/projects/${id}/confirm`), { data: { revision: 1 } })
  expect(done.status(), await done.text()).toBe(201)
}

/** The company of this owner can take payments, at a stand-in for the provider. */
export async function takesPayments(owner: string) {
  const answer = await fetch(`${process.env.API_URL}/test/payment-account/${encodeURIComponent(owner)}`, { method: 'PUT' })
  if (!answer.ok) throw new Error(await answer.text())
}

/** Shows a page of ours where the provider's page would be, and returns how to pay there. */
export async function paymentPage(page: Page) {
  await page.route('https://checkout.stripe.com/**', (route) =>
    route.fulfill({ contentType: 'text/html', body: '<h1>The payment page</h1>' }),
  )
  return async () => {
    await page.waitForURL('https://checkout.stripe.com/**')
    const ref = page.url().split('/').at(-1)
    const answer = await fetch(`${process.env.API_URL}/test/pay/${ref}`, { method: 'POST' })
    if (!answer.ok) throw new Error(await answer.text())
  }
}
