import { png } from './files.ts'
import { confirmRoof, pathOf, paymentPage } from './requests.ts'
import { freePort, startBackend, startUi, type Running } from './servers.ts'
import { expect, makeProject, test } from './test.ts'

test.describe('while billing is on', () => {
  // Its own server: billing is one setting for everybody on it.
  test.describe.configure({ mode: 'serial' })
  const usual = { UI_URL: process.env.UI_URL, API_URL: process.env.API_URL }
  const running: Running[] = []
  const operator = async (...words: string[]) => {
    const answer = await fetch(`${process.env.API_URL}/test/operator`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(words),
    })
    if (!answer.ok) throw new Error(await answer.text())
    return answer.text()
  }

  test.beforeAll(async () => {
    test.setTimeout(120_000)
    const port = await freePort()
    const backend = await startBackend(port, { BILLING_ENABLED: 'true', SELLER: 'Roof Software Ltd | 1 Main St' })
    const ui = await startUi(port)
    running.push(ui, backend)
    process.env.UI_URL = ui.url
    process.env.API_URL = backend.url
    for (const [product, credits] of [['roof', '1'], ['commercial', '3'], ['drawing', '2']]) await operator('price', product!, credits!)
    await operator('pack', 'small', '--credits', '10', '--currency', 'USD', '--amount', '4900', '--active', 'yes')
    await operator(
      'plan', 'pro', '--title', 'Pro', '--period', 'month', '--credits', '50', '--currency', 'USD',
      '--amount', '19900', '--stripe-price', 'price_1', '--active', 'yes',
    )
  })
  test.afterAll(async () => {
    Object.assign(process.env, usual)
    for (const server of running) await server.stop()
  })

  test('after paying, the page waits for the confirmation and claims nothing before', async ({ page, account: _ }) => {
    await page.goto('/projects')
    await page.getByRole('banner').getByRole('link', { name: 'Billing' }).click()
    const number = page.locator('.big-number')
    await expect(number).toHaveText('0')
    await expect(page.getByText('Commercial roof')).toBeVisible()
    await paymentPage(page)
    await page.getByRole('button', { name: 'Buy 10 credits for USD 49.00' }).click()
    await page.waitForURL('https://checkout.stripe.com/**')
    const ref = page.url().split('/').at(-1)

    await page.goto('/settings/billing')
    await expect(page.getByText('Waiting for the confirmation of your payment.')).toBeVisible()
    await expect(page.getByText('Your payment is confirmed.')).toHaveCount(0)
    await expect(page.getByRole('button', { name: /^Buy/ })).toHaveCount(0)
    await page.waitForTimeout(4000) // it has asked again meanwhile, and still claims nothing
    await expect(page.getByText('Waiting for the confirmation of your payment.')).toBeVisible()
    await expect(number).toHaveText('0')

    await fetch(`${process.env.API_URL}/test/pay/${ref}`, { method: 'POST' })
    await expect(page.getByText('Your payment is confirmed.')).toBeVisible()
    await expect(number).toHaveText('10')
    await expect(page.getByRole('row', { name: /Credits bought/ })).toContainText('+10')
    await page.reload()
    await expect(number).toHaveText('10')
    await expect(page.getByText('Your payment is confirmed.')).toHaveCount(0)
    const [receipt] = await Promise.all([
      page.waitForEvent('download'), page.getByRole('link', { name: /PDF of receipt/ }).click(),
    ])
    expect(receipt.suggestedFilename()).toMatch(/^Receipt \d+\.pdf$/)
  })

  test('coming back without paying, and a movement leads to its project', async ({ page, account }) => {
    await operator('grant', await companyOf(page.request), '5', '--reason', 'welcome')
    const id = await makeProject(page.request, png(900, 700, () => [150, 140, 130]), { source_kind: 'drawing' })
    await confirmRoof(page.request, id)
    await page.goto('/settings/billing')
    await expect(page.locator('.big-number')).toHaveText('3')
    await paymentPage(page)
    await page.getByRole('button', { name: /^Buy/ }).click()
    await page.waitForURL('https://checkout.stripe.com/**')
    await page.goto('/settings/billing')
    await page.getByRole('button', { name: 'I have not paid' }).click()
    await expect(page.getByRole('button', { name: /^Buy/ })).toBeVisible()
    await page.screenshot({ path: 'test-results/ui26-billing.png', fullPage: true })
    await page.getByRole('link', { name: 'Miller house' }).click()
    await expect(page).toHaveURL(new RegExp(`/projects/${id}$`))
    expect(account.company).toBe('Alder Roofing')
  })

  test('a plan: choose it, and cancel at the end of the period', async ({ page, account: _ }) => {
    const pay = await paymentPage(page)
    await page.goto('/settings/billing')
    await page.getByRole('button', { name: 'Choose the plan Pro' }).click()
    await pay()
    await page.goto('/settings/billing')
    await expect(page.getByText('Your plan: Pro.')).toBeVisible()
    await expect(page.locator('.big-number')).toHaveText('50')
    await expect(page.getByRole('button', { name: 'Choose the plan Pro' })).toHaveCount(0)
    await page.getByRole('button', { name: 'Cancel at the end of the period' }).click()
    const question = page.getByRole('dialog', { name: 'Cancel the plan Pro?' })
    await expect(question).toContainText('Credits you have stay.')
    await question.getByRole('button', { name: 'Cancel at the end of the period' }).click()
    await expect(page.getByText('It ends on Dec 28, 2027. Your credits stay.')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Cancel at the end of the period' })).toHaveCount(0)
  })
})

async function companyOf(request: { get: (url: string) => Promise<{ json: () => Promise<unknown> }> }) {
  const me = (await (await request.get(`${process.env.UI_URL}/api/auth/me`)).json()) as { company: { id: string } }
  return me.company.id
}

test('while billing is off, no screen speaks of credits; customers can still pay the company', async ({ page, account: _, browser }) => {
  const id = await makeProject(page.request, png(900, 700, () => [150, 140, 130]))
  await page.route('https://connect.stripe.com/**', async (route) => {
    const asked = new URL(route.request().url()).searchParams
    const back = new URL(asked.get('redirect_uri')!)
    await route.fulfill({
      status: 302, headers: { location: `${process.env.UI_URL}${back.pathname}?code=ac_1&state=${asked.get('state')}` },
    })
  })
  await page.goto('/projects')
  await page.getByRole('banner').getByRole('link', { name: 'Payments' }).click()
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Payments')
  await expect(page.getByRole('main')).not.toContainText(/credit/i)
  await page.getByRole('button', { name: 'Connect Stripe' }).click()
  await expect(page.getByText('Connected', { exact: true })).toBeVisible()
  await expect(page).toHaveURL(/settings\/billing$/)

  await page.getByRole('button', { name: 'Send a payment link' }).click()
  const form = page.getByRole('form', { name: 'Send a payment link' })
  await form.getByRole('button', { name: 'Make the link' }).click()
  await expect(form).toContainText('Choose the project it is for.')
  await expect(form).toContainText('Type an amount such as 120')
  await form.getByLabel('Project').selectOption(id)
  await form.getByLabel('Amount').fill('120')
  await form.getByLabel('Email of the customer').fill('dana@example.com')
  await form.getByRole('button', { name: 'Make the link' }).click()
  await expect(page.getByText('The link is on its way to dana@example.com.')).toBeVisible()
  const row = page.getByRole('row', { name: /USD 120\.00/ })
  await expect(row).toContainText('Not paid yet')
  await page.screenshot({ path: 'test-results/ui26-payments.png', fullPage: true })

  const [{ link }] = (await (await page.request.get('/api/customer-payments')).json()) as [{ link: string }]
  const theirs = await browser.newContext({ baseURL: process.env.UI_URL })
  const customer = await theirs.newPage()
  const pay = await paymentPage(customer)
  await customer.goto(pathOf(link))
  await customer.getByRole('button', { name: 'Pay USD 120.00' }).click()
  await pay()
  await page.reload()
  await expect(row).toContainText('Paid')
  await theirs.close()

  await page.getByRole('button', { name: 'Disconnect' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Disconnect' }).click()
  await expect(page.getByRole('button', { name: 'Connect Stripe' })).toBeVisible()
})

test('Stripe says no', async ({ page, account: _ }) => {
  await page.goto('/settings/billing/connected?error=access_denied')
  await expect(page.getByRole('alert')).toHaveText('The account was not connected.')
  await page.getByRole('link', { name: 'Back to payments' }).click()
  await expect(page.getByRole('button', { name: 'Connect Stripe' })).toBeVisible()
})
