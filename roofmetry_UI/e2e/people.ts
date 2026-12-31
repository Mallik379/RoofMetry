/** Emails, colleagues and authenticator codes for the tests about accounts. */
import { createHmac } from 'node:crypto'
import type { APIRequestContext, Page } from '@playwright/test'
import { expect, newAccount, type Account } from './test.ts'

/** The link in the newest email to this address, as a path of the app. */
export async function linkFor(email: string, page: 'invite' | 'new-password'): Promise<string> {
  let link = ''
  await expect
    .poll(async () => {
      const answer = await fetch(`${process.env.API_URL}/test/mail/${encodeURIComponent(email)}`)
      if (!answer.ok) return ''
      const { body } = (await answer.json()) as { body: string }
      link = new RegExp(`/${page}#\\S+`).exec(body)?.[0] ?? ''
      return link
    })
    .not.toBe('')
  return link
}

/** Invites somebody as the signed-in owner and returns the path of the link. */
export async function inviteOver(request: APIRequestContext, email: string, role: string) {
  const answer = await request.post(`${process.env.UI_URL}/api/team/invites`, { data: { email, role } })
  if (!answer.ok()) throw new Error(await answer.text())
  return linkFor(email, 'invite')
}

/** A colleague who has joined already. `theirs` is their own browser. */
export async function join(
  owner: APIRequestContext, theirs: APIRequestContext, role: string, account = newAccount(),
): Promise<Account> {
  const token = (await inviteOver(owner, account.email, role)).split('#')[1]
  const answer = await theirs.post(`${process.env.UI_URL}/api/invites/accept`, {
    data: { token, password: account.password },
  })
  if (!answer.ok()) throw new Error(await answer.text())
  return account
}

export async function setRole(email: string, role: 'customer' | 'partner') {
  const answer = await fetch(`${process.env.API_URL}/test/role/${encodeURIComponent(email)}/${role}`, {
    method: 'PUT',
  })
  if (!answer.ok) throw new Error(await answer.text())
}

/** What an authenticator app shows (RFC 6238). `ahead` counts steps of 30 seconds: the
 * server takes the code before and after too, and each only once. */
export function appCode(secret: string, ahead = 0): string {
  const letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'
  const bits = [...secret.replace(/[\s=]/g, '')]
    .map((c) => letters.indexOf(c).toString(2).padStart(5, '0'))
    .join('')
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((byte) => parseInt(byte, 2)))
  const step = Buffer.alloc(8)
  step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000) + ahead))
  const digest = createHmac('sha1', key).update(step).digest()
  const at = digest[digest.length - 1]! & 15
  return String((digest.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, '0')
}

/** Turns two-step sign-in on with the code of the step before, so that later ones are left. */
export async function turnOn(page: Page, account: Account) {
  await page.goto('/account')
  await page.getByRole('button', { name: 'Set it up' }).click()
  await page.getByLabel('Your password').fill(account.password)
  await page.getByRole('button', { name: 'Go on' }).click()
  await expect(page.getByRole('img', { name: 'QR code for your authenticator app' })).toBeVisible()
  const secret = await page.locator('.two-step code').innerText()
  await page.getByLabel('2. Type the code it shows').fill(appCode(secret, -1))
  await page.getByRole('button', { name: 'Turn it on' }).click()
  const codes = page.getByRole('region', { name: 'Your recovery codes' }).getByRole('listitem')
  await expect(codes).toHaveCount(10)
  return { secret, codes: await codes.allInnerTexts() }
}

export async function signInWith(page: Page, account: Account) {
  await page.getByLabel('Email').fill(account.email)
  await page.getByLabel('Password').fill(account.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}
