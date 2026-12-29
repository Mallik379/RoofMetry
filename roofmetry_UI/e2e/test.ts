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
