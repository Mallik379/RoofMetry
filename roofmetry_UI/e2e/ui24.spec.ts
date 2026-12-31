import type { Browser, BrowserContext, Page } from '@playwright/test'
import { png } from './files.ts'
import { linkFor } from './people.ts'
import { confirmRoof, finishRequest, paymentPage, requestPage, sendRequest, takesPayments } from './requests.ts'
import { expect, makeProject, newAccount, test } from './test.ts'

const plan = { name: 'plan.png', buffer: png(900, 700, () => [150, 140, 130]) }

/** Somebody who sent a request and then opens an account from the follow page. */
async function customer(browser: Browser, follow: string, email: string): Promise<{ page: Page; context: BrowserContext }> {
  const context = await browser.newContext({ baseURL: process.env.UI_URL })
  const token = follow.split('/').at(-1)
  await context.request.post('/api/public/follow/account', { data: { token } })
  const link = await linkFor(email, 'invite')
  const page = await context.newPage()
  await page.goto(link)
  await expect(page.getByRole('heading', { name: 'Your account with Alder Roofing' })).toBeVisible()
  await page.getByLabel('Password').fill('correct horse battery')
  await page.getByRole('button', { name: 'Join' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('My requests')
  return { page, context }
}

test('a customer sees, pays, downloads and asks again', async ({ page: owner, account, browser }) => {
  await takesPayments(account.email)
  const { key } = await requestPage(owner.request)
  const { email } = newAccount()
  const follow = await sendRequest(owner.request, key, { contact_email: email }, plan)
  await finishRequest(owner.request)
  await requestPage(owner.request, { customer_payment: true })
  await sendRequest(owner.request, key, { contact_email: email, products: ['roof', 'fascia'] })
  const { page, context } = await customer(browser, follow, email)

  const rows = page.getByRole('row')
  await expect(rows.nth(1)).toContainText('12 E Sample St')
  await expect(rows.nth(1)).toContainText('Roof, fascia and soffit')
  await expect(rows.nth(1)).toContainText('Waiting for payment')
  await expect(rows.nth(2)).toContainText('Ready')
  await page.screenshot({ path: 'test-results/ui24-requests.png' })
  const [file] = await Promise.all([
    page.waitForEvent('download'), rows.nth(2).getByRole('button', { name: 'Download PDF' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('roof-report.pdf')
  const pay = await paymentPage(page)
  await rows.nth(1).getByRole('button', { name: 'Pay $42' }).click()
  await pay()
  await page.goto('/my-requests')
  await expect(rows.nth(1)).toContainText('Received')

  // The same form as for visitors, without asking who they are again.
  await page.getByRole('main').getByRole('link', { name: 'New request' }).click()
  const form = page.frameLocator('iframe')
  await form.getByLabel(/PDF, DXF or picture/).setInputFiles({ ...plan, mimeType: 'image/png' })
  await form.getByRole('button', { name: 'Next, your details' }).click()
  await form.getByLabel('Name').fill('Dana Whitlock')
  await expect(form.getByLabel('Email')).toHaveCount(0)
  await form.getByLabel(/may use these details/).check()
  await page.screenshot({ path: 'test-results/ui24-form.png' })
  await form.getByRole('button', { name: 'Send the request' }).click()
  await expect(page.getByText('Your request is sent.')).toBeVisible()
  await expect(rows).toHaveCount(4)
  await context.close()
})

test('nothing a customer can press answers "not allowed"', async ({ page: owner, account: _, browser }) => {
  const { key } = await requestPage(owner.request)
  const { email } = newAccount()
  const follow = await sendRequest(owner.request, key, { contact_email: email }, plan)
  await finishRequest(owner.request)
  const { page, context } = await customer(browser, follow, email)
  const refused: string[] = []
  page.on('response', (r) => {
    if (r.status() === 403 || r.status() === 401) refused.push(`${r.status()} ${r.request().method()} ${new URL(r.url()).pathname}`)
  })
  // Every page that a link leads to, starting at the first one.
  const todo = ['/my-requests']
  const seen = new Set<string>()
  while (todo.length > 0) {
    const path = todo.pop()!
    if (seen.has(path)) continue
    seen.add(path)
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    todo.push(...await page.locator('a[href^="/"]').evaluateAll((all) => all.map((a) => a.getAttribute('href')!)))
    // And every button, except those that end the session.
    const names = await page.getByRole('button').allInnerTexts()
    for (const [i, name] of names.entries()) {
      if (/sign out/i.test(name)) continue
      await page.goto(path)
      await page.waitForLoadState('networkidle')
      const button = page.getByRole('button').nth(i)
      if (await button.isEnabled()) await button.click()
      await page.waitForLoadState('networkidle')
      await expect(page.getByText(/not allowed|may not/i)).toHaveCount(0)
    }
  }
  expect([...seen].sort()).toEqual(['/account', '/my-requests', '/my-requests/new', new URL(follow).pathname].sort())
  expect(refused).toEqual([])
  await context.close()
})

test('a company that takes no requests has no button for them', async ({ page: owner, account: _, browser }) => {
  const { key, slug } = await requestPage(owner.request)
  const { email } = newAccount()
  const follow = await sendRequest(owner.request, key, { contact_email: email })
  const { page, context } = await customer(browser, follow, email)
  await expect(page.getByRole('link', { name: 'New request' })).toHaveCount(2)
  await owner.request.put('/api/websites/page', { data: { slug, open: false } })
  await page.reload()
  await expect(page.getByRole('row', { name: /12 E Sample St/ })).toBeVisible()
  await expect(page.getByRole('link', { name: 'New request' })).toHaveCount(0)
  await context.close()
})

test('the team shares a project with a customer', async ({ page, account: _, browser }) => {
  const { key } = await requestPage(page.request)
  const { email } = newAccount()
  const follow = await sendRequest(page.request, key, { contact_email: email })
  const theirs = await customer(browser, follow, email)
  const id = await makeProject(page.request, plan.buffer, { address: '18 Alder Lane', source_kind: 'drawing' })
  await confirmRoof(page.request, id)
  await page.request.post(`/api/projects/${id}/reports`, { data: { product: 'roof', customer: '', waste_pct: 10 } })
  await page.goto(`/projects/${id}`)
  await page.getByRole('navigation', { name: 'Steps' }).getByRole('button', { name: 'Report', exact: true }).click()
  const share = page.getByRole('region', { name: 'Share with a customer' })
  await share.getByLabel('Somebody without an account').fill('new-customer@example.com')
  await share.getByRole('button', { name: 'Invite' }).click()
  await expect(share.getByRole('status')).toContainText('gets a link to open an account')
  await share.getByLabel('Customer').selectOption(email)
  await share.getByRole('button', { name: 'Share' }).click()
  await expect(share).toContainText(`${email} sees this project`)
  await theirs.page.reload()
  const row = theirs.page.getByRole('row', { name: /18 Alder Lane/ })
  await expect(row).toContainText('Ready')
  const [file] = await Promise.all([
    theirs.page.waitForEvent('download'), row.getByRole('button', { name: 'Download PDF' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('roof-report.pdf')
  await share.getByRole('button', { name: 'Stop sharing' }).click()
  await expect(share.getByRole('button', { name: 'Share' })).toBeVisible()
  await theirs.page.reload()
  await expect(theirs.page.getByRole('heading', { name: 'My requests' })).toBeVisible()
  await expect(row).toHaveCount(0)
  await theirs.context.close()
})
