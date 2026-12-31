import { billingOn, companyOf, operator } from './billing.ts'
import { png } from './files.ts'
import { join, linkFor } from './people.ts'
import { confirmRoof, paymentPage } from './requests.ts'
import { expect, makeProject, newAccount, test } from './test.ts'

let usual = async () => {}
test.beforeAll(async () => {
  test.setTimeout(120_000)
  usual = await billingOn()
})
test.afterAll(() => usual())

test('a partner adds a company, sees its numbers and the commission, and nothing it measured', async ({
  page, browser, account,
}) => {
  test.setTimeout(90_000)
  const mine = await companyOf(page.request)
  await operator('partner', mine, '--share', '10')
  await operator('partner-user', account.email, mine)
  await page.goto('/')
  await expect(page).toHaveURL(/\/partner$/)
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Companies you brought')
  await expect(page.getByText('There is no company yet.')).toBeVisible()

  // The new owner opens the invite, and measures and pays like everybody else.
  const owner = { ...newAccount(), company: 'Birch and Sons' }
  await page.getByRole('button', { name: 'Add a company' }).click()
  await page.getByLabel('Name of the company').fill(owner.company)
  await page.getByLabel('Email of its owner').fill(owner.email)
  await page.getByRole('button', { name: 'Add and send the invite' }).click()
  await expect(page.getByRole('status')).toContainText(`Birch and Sons is added. The invite for ${owner.email} is on its way`)
  const theirs = await browser.newContext({ baseURL: process.env.UI_URL })
  const them = await theirs.newPage()
  const token = (await linkFor(owner.email, 'invite')).split('#')[1]
  const joined = await them.request.post('/api/invites/accept', { data: { token, password: owner.password } })
  expect(joined.ok()).toBe(true)
  const pay = await paymentPage(them)
  await them.goto('/settings/billing')
  await them.getByRole('button', { name: /^Buy/ }).click()
  await pay()
  const secret = { name: 'Secret villa', address: '7 Hidden Lane' }
  const id = await makeProject(them.request, png(900, 700, () => [150, 140, 130]), { source_kind: 'drawing', ...secret })
  await confirmRoof(them.request, id)

  const answers: string[] = []
  page.on('response', async (r) => { if (r.url().includes('/api/')) answers.push(await r.text().catch(() => '')) })
  await page.reload()
  const row = page.getByRole('row', { name: /Birch and Sons Since/ })
  await expect(row.getByRole('cell').nth(1)).toHaveText('1')
  await expect(row.getByRole('cell').nth(2)).toHaveText('1')
  await expect(page.locator('.big-number')).toHaveText('USD 4.90')
  await expect(page.getByText('10%')).toBeVisible()
  await expect(page.getByRole('row', { name: /Birch and Sons.*Due to you.*USD 4\.90/ })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui27-partner.png', fullPage: true })

  // Neither the page nor what the server sent for it names an address or a customer.
  await page.waitForLoadState('networkidle')
  const seen = [await page.locator('body').innerText(), ...answers].join('\n')
  expect(answers.length).toBeGreaterThan(2)
  for (const word of [secret.name, secret.address, owner.email, id]) expect(seen).not.toContain(word)

  await operator('settle', mine, 'USD', '490', '--reason', 'transfer 1')
  await page.reload()
  await expect(page.getByText('Nothing at the moment.')).toBeVisible()
  await expect(page.getByRole('definition').filter({ hasText: 'USD 4.90' })).toBeVisible()
  await theirs.close()
})

test('an ended partnership says so, and others are led away', async ({ page, browser, account: _ }) => {
  const mine = await companyOf(page.request)
  await operator('partner', mine, '--share', '10')
  const theirs = await browser.newContext({ baseURL: process.env.UI_URL })
  const partner = await theirs.newPage()
  const account = await join(page.request, partner.request, 'staff')
  await operator('partner-user', account.email, mine)
  await page.goto('/partner') // the owner has no partner page
  await expect(page).toHaveURL(/\/projects$/)
  await partner.goto('/partner')
  await expect(partner.getByRole('button', { name: 'Add a company' })).toBeVisible()
  await operator('partner', mine, '--share', 'none')
  await partner.reload()
  await expect(partner.getByText('This partnership has ended. Ask us if that is wrong.')).toBeVisible()
  await theirs.close()
})
