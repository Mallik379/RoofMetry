import AxeBuilder from '@axe-core/playwright'
import type { Page } from '@playwright/test'
import { planPdf, png } from './files.ts'
import { finishRequest, pathOf, paymentPage, requestPage, sendRequest, takesPayments } from './requests.ts'
import { expect, test } from './test.ts'

const wide = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - innerWidth)

/** What a screen reader needs: names, roles, order of headings, contrast. */
async function readable(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze()
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([])
}

/** Presses Tab until the wanted thing has the focus: nobody may need a mouse. */
async function tabTo(page: Page, name: RegExp) {
  const seen: string[] = []
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press('Tab')
    const now = await page.evaluate(() => {
      const e = document.activeElement as HTMLElement & { labels?: NodeListOf<HTMLElement> }
      return e.getAttribute('aria-label') ?? (e.labels?.[0]?.innerText || e.innerText || '')
    })
    if (name.test(now)) return
    seen.push(now)
  }
  throw new Error(`${name} was not reached: ${seen.join(' | ')}`)
}

test('the form at 320 px, only with the keyboard, readable for a screen reader', async ({ page, account: _ }) => {
  const { slug } = await requestPage(page.request)
  await page.setViewportSize({ width: 320, height: 640 })
  await page.goto(`/r/${slug}`)
  const step = (name: string) => expect(page.locator('[aria-current=step]')).toContainText(name)
  await step('Address or drawing')
  await readable(page)
  expect(await wide(page)).toBeLessThanOrEqual(0)

  await tabTo(page, /^Address$/)
  await page.keyboard.type('12 E Sample St, Lexington, KY')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: '2 places found. Which one is it?' })).toBeFocused()
  await readable(page)
  await tabTo(page, /12 E Sample St/i)
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Is this your building?' })).toBeFocused()
  await step('Your building')
  await expect(page.getByRole('button', { name: 'Building 1, at the address' })).toHaveAttribute('aria-pressed', 'true')
  await readable(page)
  expect(await wide(page)).toBeLessThanOrEqual(0)
  await page.screenshot({ path: 'test-results/ui23-form.png', fullPage: true })

  await tabTo(page, /The outline is not right/)
  await page.keyboard.press('Enter')
  await page.getByRole('heading', { name: 'Is this your building?' }).focus()
  await page.keyboard.press('Shift+Tab')
  const corner = page.locator('circle:focus')
  await expect(corner).toHaveAccessibleName(/Move it with the arrow keys/)
  const before = Number(await corner.getAttribute('cx'))
  await page.keyboard.press('ArrowLeft')
  expect(Number(await corner.getAttribute('cx'))).toBe(before - 4)
  await readable(page)
  await tabTo(page, /The outline is right now/)
  await page.keyboard.press('Enter')

  await tabTo(page, /Gutters/)
  await page.keyboard.press('Space')
  await expect(page.locator('#say')).toHaveText('Total $45.00')
  await expect(page.getByRole('checkbox', { name: /Gutters/ })).toBeFocused()
  await tabTo(page, /Next, your details/)
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Your details' })).toBeFocused()
  await readable(page)
  expect(await wide(page)).toBeLessThanOrEqual(0)
  await tabTo(page, /^Name$/)
  await page.keyboard.type('Dana Whitlock')
  await tabTo(page, /^Email$/)
  await page.keyboard.type('dana@example.com')
  await tabTo(page, /may use these details/)
  await page.keyboard.press('Space')
  await tabTo(page, /Send the request/)
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Thank you' })).toBeFocused()
  await readable(page)
  const link = await page.getByRole('link', { name: 'Open your request' }).getAttribute('href')
  await page.goto(pathOf(link!))
  await expect(page.getByRole('heading', { level: 1, name: 'We have your request' })).toBeVisible()
  expect(await wide(page)).toBeLessThanOrEqual(0)
})

test('a mistake in the form keeps the focus and says what is wrong', async ({ page, account: _ }) => {
  const { slug } = await requestPage(page.request)
  await page.goto(`/r/${slug}`)
  await page.getByLabel('Address', { exact: true }).fill('nowhere at all')
  await page.getByLabel('Address', { exact: true }).press('Enter')
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(page.getByLabel('Address', { exact: true })).toBeFocused()
  await expect(page.getByLabel('Address', { exact: true })).toHaveValue('nowhere at all')
})

test('the follow page: pay, wait for the confirmation, then download', async ({ page, account }) => {
  await takesPayments(account.email)
  const { key } = await requestPage(page.request, { customer_payment: true })
  const link = await sendRequest(page.request, key, { products: ['roof', 'gutter'] })
  const pay = await paymentPage(page)
  await page.goto(pathOf(link))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Your request waits for its payment')
  await expect(page.getByRole('banner')).toContainText('Alder Roofing')
  const steps = page.getByRole('list', { name: 'Where your request stands' }).getByRole('listitem')
  await expect(steps).toHaveText([/^Received, done/, /^Paid, now\$45$/, /^Being measured, later/, /^Ready, later/])
  await expect(page.getByRole('img', { name: 'Aerial photo with the building you chose' })).toBeVisible()
  await readable(page)

  // Going there and back proves nothing.
  await page.getByRole('button', { name: 'Pay $45' }).click()
  await page.waitForURL('https://checkout.stripe.com/**')
  await page.goto(pathOf(link))
  await expect(page.getByText('Waiting for the confirmation of your payment.')).toBeVisible()
  await page.getByRole('button', { name: 'I have not paid' }).click()
  await page.getByRole('button', { name: 'Pay $45' }).click()
  await pay()
  await page.goto(pathOf(link))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('We have your request')
  await expect(steps.nth(1)).toContainText('$45')
  await expect(page.getByRole('button', { name: /^Pay/ })).toHaveCount(0)
  await page.screenshot({ path: 'test-results/ui23-follow.png', fullPage: true })
})

test('the confirmation arrives while the page waits', async ({ page, account }) => {
  await takesPayments(account.email)
  const { key } = await requestPage(page.request, { customer_payment: true })
  const link = pathOf(await sendRequest(page.request, key))
  await page.goto(link)
  await paymentPage(page)
  await page.getByRole('button', { name: 'Pay $30' }).click()
  await page.waitForURL('https://checkout.stripe.com/**')
  const ref = page.url()
  await page.goto(link)
  await expect(page.getByText('Waiting for the confirmation')).toBeVisible()
  await fetch(`${process.env.API_URL}/test/pay/${ref.split('/').at(-1)}`, { method: 'POST' })
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('We have your request')
})

test('a finished request can be downloaded, and leads to an account', async ({ page, account: _ }) => {
  const { key } = await requestPage(page.request)
  const link = await sendRequest(page.request, key, { contact_email: 'nobody-here@example.com' }, { name: 'plan.png', buffer: png(900, 700, () => [150, 140, 130]) })
  await page.goto(pathOf(link))
  await expect(page.getByText('plan.png. Roof.')).toBeVisible()
  await finishRequest(page.request)
  await page.reload()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Your measurement is ready')
  const [file] = await Promise.all([
    page.waitForEvent('download'), page.getByRole('button', { name: 'Download the report: roof (PDF)' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('roof-report.pdf')
  await page.getByRole('button', { name: 'Send me a link to open one' }).click()
  await expect(page.getByText('We sent a link to the email address of this request.')).toBeVisible()
  await readable(page)
})

test('links that are not valid say so, and a drawing goes through the form', async ({ page, account: _ }) => {
  await page.goto('/o/not-a-link')
  await expect(page.getByRole('alert')).toHaveText('This link is not valid, or no longer.')
  await page.goto('/pay#wrong')
  await expect(page.getByRole('alert')).toHaveText('This link is not valid, or no longer.')
  const { slug } = await requestPage(page.request)
  await page.goto(`/r/${slug}`)
  await page.getByLabel(/PDF, DXF or picture/).setInputFiles({ name: 'plan.pdf', mimeType: 'application/pdf', buffer: planPdf() })
  await expect(page.locator('.total')).toContainText('$25.00')
  await readable(page)
})

test('a payment link of the company', async ({ page, account }) => {
  await takesPayments(account.email)
  const project = await page.request.post(`${process.env.UI_URL}/api/projects`, {
    multipart: { name: 'Miller house', source_kind: 'photo', file: { name: 'r.png', mimeType: 'image/png', buffer: png(900, 700, () => [150, 140, 130]) } },
  })
  const { id } = (await project.json()) as { id: string }
  const asked = await page.request.post(`${process.env.UI_URL}/api/projects/${id}/payment-link`, {
    data: { amount_minor: 12000, currency: 'USD' },
  })
  const { link } = (await asked.json()) as { link: string }
  const pay = await paymentPage(page)
  await page.goto(pathOf(link))
  await expect(page.getByRole('main')).toContainText('USD 120.00')
  await readable(page)
  await page.getByRole('button', { name: 'Pay USD 120.00' }).click()
  await pay()
  await page.goto(pathOf(link))
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Thank you, it is paid')
})
