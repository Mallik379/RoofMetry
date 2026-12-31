import type { Page } from '@playwright/test'
import { appCode, inviteOver, linkFor } from './people.ts'
import { expect, signUp, test, type Account } from './test.ts'

/** Turns two-step sign-in on with the code of the step before, so that later ones are left. */
async function turnOn(page: Page, account: Account) {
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

async function signInWith(page: Page, account: Account) {
  await page.getByLabel('Email').fill(account.email)
  await page.getByLabel('Password').fill(account.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('two-step sign-in: with a code, with a recovery code, and after a password reset', async ({
  page, account,
}) => {
  test.setTimeout(90_000)
  const { secret, codes } = await turnOn(page, account)
  await page.getByRole('button', { name: 'I have saved them' }).click()
  await expect(page.getByText('10 recovery codes left.')).toBeVisible()

  // With a code from the app; a wrong one first.
  const heading = page.getByRole('heading', { name: 'Enter your code' })
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await signInWith(page, account)
  await expect(heading).toBeVisible()
  await expect(page.getByLabel('Six-digit code')).toBeFocused()
  await page.getByLabel('Six-digit code').fill('12345')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText('This code is not right')
  await page.screenshot({ path: 'test-results/ui15-code.png' })
  await page.getByLabel('Six-digit code').fill(appCode(secret))
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Your account' })).toBeVisible() // where it was left

  // With a recovery code, which works once.
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await signInWith(page, account)
  await page.getByRole('button', { name: 'Use a recovery code' }).click()
  await page.getByLabel('Recovery code').fill(codes[0]!)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByText('9 recovery codes left.')).toBeVisible()
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await signInWith(page, account)
  await page.getByRole('button', { name: 'Use a recovery code' }).click()
  await page.getByLabel('Recovery code').fill(codes[0]!)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText('it was used already')
  await page.getByRole('button', { name: 'Back' }).click()

  // After a password reset the second step is still asked for.
  await page.getByRole('link', { name: 'Forgot your password?' }).click()
  await page.getByLabel('Email').fill(account.email)
  await page.getByRole('button', { name: 'Send the link' }).click()
  await expect(page.getByRole('status')).toContainText('a link is on its way')
  const link = await linkFor(account.email, 'new-password')
  await page.goto('about:blank')
  await page.goto(link)
  await page.getByLabel('New password').fill('a brand new password')
  await page.getByRole('button', { name: 'Save the new password' }).click()
  await expect(page.getByRole('status')).toContainText('Your password is changed.')
  await signInWith(page, { ...account, password: 'a brand new password' })
  await expect(heading).toBeVisible()
  await page.getByLabel('Six-digit code').fill(appCode(secret, 1))
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()

  await page.goto('about:blank')
  await page.goto(link)
  await page.getByLabel('New password').fill('yet another password')
  await page.getByRole('button', { name: 'Save the new password' }).click()
  await expect(page.getByRole('alert')).toContainText('This link was used already')
})

test('recovery codes: copy, print, new ones, and switching it off', async ({ page, account, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto('/account')
  await page.getByRole('button', { name: 'Set it up' }).click()
  await page.getByLabel('Your password').fill('a wrong password')
  await page.getByRole('button', { name: 'Go on' }).click()
  await expect(page.getByRole('alert')).toHaveText('Your password is not right.')
  await page.getByRole('button', { name: 'Cancel' }).click()

  await page.getByRole('button', { name: 'Set it up' }).click()
  await page.getByLabel('Your password').fill(account.password)
  await page.getByRole('button', { name: 'Go on' }).click()
  await expect(page.getByRole('img', { name: 'QR code for your authenticator app' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui15-account.png' })
  const { secret, codes } = await turnOn(page, account)
  await page.screenshot({ path: 'test-results/ui15-codes.png' })
  await page.getByRole('button', { name: 'Copy' }).click()
  await expect(page.getByText('Copied.')).toBeVisible()
  expect((await page.evaluate(() => navigator.clipboard.readText())).split(/\r?\n/)).toEqual(codes)

  await page.evaluate(() => {
    window.print = () => void (document.title = 'printed')
  })
  await page.getByRole('button', { name: 'Print' }).click()
  await expect(page).toHaveTitle('printed')
  await page.emulateMedia({ media: 'print' })
  await expect(page.getByText(codes[9]!)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Password' })).toBeHidden()
  await page.emulateMedia({ media: null })
  await page.getByRole('button', { name: 'I have saved them' }).click()
  await expect(page.getByText(codes[0]!)).toHaveCount(0)

  await page.getByRole('button', { name: 'New recovery codes' }).click()
  await page.getByLabel('Your password').fill(account.password)
  await page.getByLabel('Code from the app, or a recovery code').fill(codes[3]!)
  await page.getByRole('button', { name: 'Make new codes' }).click()
  const fresh = page.getByRole('region', { name: 'Your recovery codes' }).getByRole('listitem')
  await expect(fresh).toHaveCount(10)
  expect(await fresh.allInnerTexts()).not.toContain(codes[0])
  await page.getByRole('button', { name: 'I have saved them' }).click()

  await page.getByRole('button', { name: 'Switch it off' }).click()
  await page.getByLabel('Your password').fill(account.password)
  await page.getByLabel('Code from the app, or a recovery code').fill(appCode(secret))
  await page.getByRole('button', { name: 'Switch it off' }).click()
  await expect(page.getByText('Two-step sign-in is off.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Set it up' })).toBeVisible()
})

test('change the password, and sign out everywhere', async ({ page, account, browser, baseURL }) => {
  const elsewhere = await browser.newContext({ baseURL })
  const signInThere = (password: string) =>
    elsewhere.request.post('/api/auth/login', { data: { email: account.email, password } })
  const there = async () => (await elsewhere.request.get('/api/auth/me')).status()
  expect((await signInThere(account.password)).ok()).toBe(true)

  await page.goto('/account')
  await page.getByLabel('Current password').fill('a wrong password')
  await page.getByLabel('New password').fill('short')
  await page.getByRole('button', { name: 'Change password' }).click()
  await expect(page.getByText('This password is too short.')).toBeVisible()
  await page.getByLabel('New password').fill('a brand new password')
  await page.getByRole('button', { name: 'Change password' }).click()
  await expect(page.getByRole('alert')).toHaveText('Your password is not right.')
  await page.getByLabel('Current password').fill(account.password)
  await page.getByRole('button', { name: 'Change password' }).click()
  await expect(page.getByText('Your password is changed.')).toBeVisible()
  expect(await there()).toBe(401)

  expect((await signInThere('a brand new password')).ok()).toBe(true)
  await page.getByRole('button', { name: 'Sign out everywhere' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  expect(await there()).toBe(401)
  await elsewhere.close()
})

test('an invite for somebody with an account and two-step sign-in', async ({
  page, account, browser, baseURL,
}) => {
  const { secret } = await turnOn(page, account)
  const other = await browser.newContext()
  await signUp(other.request, baseURL!, { ...account, email: `boss.${account.email}`, company: 'Birch Roofs' })
  const link = await inviteOver(other.request, account.email, 'manager')
  await other.close()
  await page.getByRole('button', { name: 'I have saved them' }).click()
  await page.goto('about:blank')
  await page.goto(link)
  await expect(page.getByText('You have an account already.')).toBeVisible()
  await page.getByLabel('Password').fill('a wrong password')
  await page.getByRole('button', { name: 'Join' }).click()
  await expect(page.getByRole('alert')).toContainText('Its password is not right')
  await page.getByLabel('Password').fill(account.password)
  await page.getByRole('button', { name: 'Join' }).click()
  await page.getByLabel('Six-digit code').fill(appCode(secret))
  await page.getByRole('button', { name: 'Join' }).click()
  await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()
  await expect(page.getByRole('banner')).toContainText('Birch Roofs')
})
