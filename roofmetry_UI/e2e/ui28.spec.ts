import { randomUUID } from 'node:crypto'
import { operator } from './billing.ts'
import { appCode, signInWith, turnOn } from './people.ts'
import { expect, test } from './test.ts'

const post = async (path: string) => {
  const answer = await fetch(`${process.env.API_URL}/test/${path}`, { method: 'POST' })
  if (!answer.ok) throw new Error(await answer.text())
}

test('the platform page: alerts, sources and checks', async ({ page, account }) => {
  test.setTimeout(100_000)
  // Without the right it is not in the menu, and the address leads away.
  await page.goto('/platform')
  await expect(page).toHaveURL(/\/projects$/)
  await expect(page.getByRole('link', { name: 'API' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Platform' })).toHaveCount(0)

  // With the right, but without two-step sign-in, it says what to do.
  await operator('staff', account.email, 'admin')
  await page.reload()
  const menu = page.getByRole('banner')
  await menu.getByRole('link', { name: 'Platform' }).click()
  await expect(page.getByRole('alert')).toContainText('Switch on two-step sign-in, then sign in with your code.')
  const { secret } = await turnOn(page, account)
  await page.getByRole('button', { name: 'I have saved them' }).click()
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await signInWith(page, account)
  await page.getByLabel('Six-digit code').fill(appCode(secret))
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Your account' })).toBeVisible()

  const payment = randomUUID()
  await post(`payment-alert/${payment}`)
  await post('checks?photos_down=true')
  await menu.getByRole('link', { name: 'Platform' }).click()
  await expect(menu).toContainText('Roofmetry') // this page is about the app, not about a company
  await expect(page.getByRole('list', { name: 'Numbers' })).toContainText('open alerts')
  await expect(page.getByText('The worker is not running')).toHaveCount(0)

  // Each alert says what happened, since when, and what to do.
  const alerts = page.getByRole('region', { name: 'Alerts' })
  const items = alerts.locator('.alerts > li')
  await expect(items.first()).toBeVisible()
  for (const item of await items.all()) {
    await expect(item.getByRole('heading')).not.toBeEmpty()
    await expect(item.locator('h3 + p')).toHaveText(/\S.{10,}/)
    await expect(item.getByText(/Since (Today, \d\d:\d\d|Yesterday|\w{3} \d)/)).toBeVisible()
    await expect(item.getByText(/^What to do: \S.{10,}/)).toBeVisible()
  }
  const photos = items.filter({ hasText: 'KyFromAbove, photos' })
  await expect(photos).toContainText('It does not answer. New projects there wait or go without it (Kentucky).')
  await expect(photos).toContainText('Look at the website of the source.')
  await expect(photos.getByRole('button')).toHaveText(['Noted: KyFromAbove, photos'])
  const paid = items.filter({ hasText: 'differs from the order' })
  await expect(paid).toContainText('Pay it back there, or give the credits')
  await expect(paid.getByRole('button', { name: /^Approve/ })).toBeVisible()
  const source = page.getByRole('region', { name: 'Photo and height sources' }).getByRole('row', { name: /KyFromAbove Kentucky Photos/ })
  await expect(source).toContainText('Problem')
  await expect(source).toContainText('Today')
  await page.screenshot({ path: 'test-results/ui28-platform.png', fullPage: true })

  // A decision needs a note.
  await paid.getByRole('button', { name: /^Reject/ }).click()
  const question = page.getByRole('dialog', { name: 'Reject this payment?' })
  await expect(question).toContainText('It moves no money and gives no credits')
  await question.getByRole('button', { name: 'Reject' }).click()
  await expect(question).toContainText('Write what you found or did.')
  await question.getByLabel('Note').fill('Paid back at Stripe.')
  await question.getByRole('button', { name: 'Reject' }).click()
  await expect(paid).toHaveCount(0)
  await alerts.getByText('Closed alerts').click()
  await expect(alerts.getByText(/Rejected, Today, \d\d:\d\d: Paid back at Stripe\./)).toBeVisible()

  // "Run now": says that it waits, and shows the new result when it is there.
  const check = page.getByRole('region', { name: 'Checks' }).getByRole('row', { name: /KyFromAbove, photos/ })
  await expect(check).toContainText('Problem')
  await check.getByRole('button', { name: /^Run now/ }).click()
  await expect(check).toContainText('Waiting for the worker…')
  await post('checks')
  await expect(check).toContainText('Working')
  await expect(source).toContainText('Working')
  await expect(photos).toContainText('Its check was fine after that.')
  await photos.getByRole('button', { name: /^Noted/ }).click()
  await page.getByLabel('Note').fill('It is back.')
  await page.getByRole('dialog').getByRole('button', { name: 'Noted' }).click()
  await expect(photos).toHaveCount(0)

  await menu.getByRole('link', { name: 'Back to Alder Roofing' }).click()
  await expect(page).toHaveURL(/\/projects$/)
  await expect(menu).toContainText('Alder Roofing')
})
