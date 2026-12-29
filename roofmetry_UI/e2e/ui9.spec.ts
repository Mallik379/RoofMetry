import { expect, newAccount, signUp, test } from './test.ts'

test('sign up, sign out and sign in, and back to the page that was asked for', async ({ page }) => {
  const account = newAccount()
  await page.goto('/projects?x=1')
  await expect(page).toHaveURL(/\/sign-in$/)
  await expect(page.getByText('Roofmetry')).toBeVisible()
  await page.getByRole('link', { name: 'Create an account' }).click()
  await page.getByLabel('Company name').fill(account.company)
  await page.getByLabel('Email').fill(account.email)
  await page.getByLabel('Password').fill('too short')
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByText('This password is too short.')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui9-sign-up.png' })
  await page.getByLabel('Password').fill(account.password)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page).toHaveURL(/\/projects\?x=1$/)
  await expect(page.getByRole('banner')).toContainText(account.company)
  await expect(page.getByText('Roofmetry')).toHaveCount(0)

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await page.getByLabel('Email').fill(account.email)
  await page.getByLabel('Password').fill('a wrong password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toHaveText('The email or the password is not right.')
  await expect(page.getByLabel('Email')).toHaveValue(account.email)
  await page.getByLabel('Password').fill(account.password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()
})

test('an email that is taken says so and keeps what was typed', async ({ page, account }) => {
  await page.context().clearCookies()
  await page.goto('/sign-up')
  await page.getByLabel('Company name').fill('Second try')
  await page.getByLabel('Email').fill(account.email)
  await page.getByLabel('Password').fill(account.password)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('alert')).toContainText('already an account')
  await expect(page.getByLabel('Company name')).toHaveValue('Second try')
})

test('signed out in a second tab: sign in again and go on', async ({
  page, context, account, browser, baseURL,
}) => {
  await page.goto('/projects')
  await expect(page.getByText('Measure your first roof')).toBeVisible()
  const second = await context.newPage()
  await second.goto('/projects')
  await second.getByRole('button', { name: 'Sign out' }).click()
  await expect(second.getByRole('heading', { name: 'Sign in' })).toBeVisible()

  // Any request that needs a sign-in now asks for it, without leaving the page.
  await page.getByRole('link', { name: 'Skip to the content' }).focus()
  await page.evaluate(() => {
    history.pushState(null, '', '/elsewhere')
    dispatchEvent(new PopStateEvent('popstate'))
  })
  await page.getByRole('link', { name: 'Go to your projects' }).click()
  const dialog = page.getByRole('dialog', { name: 'Please sign in again' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByLabel('Email')).toHaveValue(account.email)
  await expect(dialog.getByLabel('Password')).toBeFocused()
  await page.keyboard.press('Escape')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await page.screenshot({ path: 'test-results/ui9-session-ended.png' })

  // An account of another company cannot take over this work.
  const otherContext = await browser.newContext()
  const other = await signUp(otherContext.request, baseURL!)
  await otherContext.close()
  await dialog.getByLabel('Email').fill(other.email)
  await dialog.getByLabel('Password').fill(other.password)
  await dialog.getByRole('button', { name: 'Sign in and save' }).click()
  await expect(dialog.getByRole('alert')).toContainText('belongs to another company')

  await dialog.getByLabel('Email').fill(account.email)
  await dialog.getByLabel('Password').fill(account.password)
  await dialog.getByRole('button', { name: 'Sign in and save' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('Measure your first roof')).toBeVisible()
})
