/** Customers of a company, over the API, as the public form does it. */
import type { APIRequestContext } from '@playwright/test'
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
