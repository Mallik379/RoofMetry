import { randomUUID } from 'node:crypto'
import { test as base, type APIRequestContext } from '@playwright/test'

export { expect } from '@playwright/test'

export interface Account {
  company: string
  email: string
  password: string
}

export const newAccount = (): Account => ({
  company: 'Alder Roofing',
  email: `${randomUUID()}@example.com`,
  password: 'correct horse battery',
})

/** Signs up; the cookie stays with whoever `request` belongs to. */
export async function signUp(request: APIRequestContext, url: string, account = newAccount()) {
  const answer = await request.post(`${url}/api/auth/signup`, {
    data: { company_name: account.company, email: account.email, password: account.password },
  })
  if (!answer.ok()) throw new Error(await answer.text())
  return account
}

/** Every test opens the UI that global-setup.ts started. A test that asks for `account`
 * begins signed in, as the owner of a new company. */
export const test = base.extend<{ account: Account }>({
  baseURL: async ({}, use) => {
    await use(process.env.UI_URL)
  },
  account: async ({ page, baseURL }, use) => {
    await use(await signUp(page.request, baseURL!))
  },
})

/** Makes a project over the API and returns its id. */
export async function makeProject(
  request: APIRequestContext,
  file: Buffer,
  fields: { name?: string; address?: string; source_kind?: 'photo' | 'drawing'; display_units?: 'ft' | 'm' } = {},
): Promise<string> {
  const answer = await request.post(`${process.env.UI_URL}/api/projects`, {
    multipart: {
      name: 'Miller house',
      source_kind: 'photo',
      ...fields,
      file: { name: 'roof.png', mimeType: 'image/png', buffer: file },
    },
  })
  if (!answer.ok()) throw new Error(await answer.text())
  return ((await answer.json()) as { id: string }).id
}

/** Lets the real preparation run for one address project; see e2e/saved_maps.py. */
export async function prepare(
  project: string,
  plan: {
    photos?: Record<number, 'clear' | 'half_black'>
    heights?: number | null | 'down'
    photos_down?: boolean
    /** A coarse national photo is there while the others are down. */
    rough?: boolean
    stop_before?: 'photos' | 'heights' | 'drawing'
  } = {},
) {
  const answer = await fetch(`${process.env.API_URL}/test/prepare/${project}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(plan),
  })
  if (!answer.ok) throw new Error(await answer.text())
}

/** An address project for the made-up house at 12 E Sample St; prepare() goes on with it. */
export async function addressProject(request: APIRequestContext, name = 'Miller house') {
  const answer = await request.post(`${process.env.UI_URL}/api/projects/from-address`, {
    data: {
      name, display_units: 'm', label: '12 E Sample St, Lexington, KY 40507',
      match: 'exact', lon: -84.5, lat: 38.05, building_id: 'home',
    },
  })
  if (!answer.ok()) throw new Error(await answer.text())
  return ((await answer.json()) as { id: string }).id
}
