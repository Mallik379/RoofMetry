import { randomUUID } from 'node:crypto'
import type { Page } from '@playwright/test'
import { expect, test } from './test.ts'

const API = () => process.env.API_URL!

async function newKey(page: Page, name: string, rights: string[] = []) {
  await page.getByRole('button', { name: 'Create a key' }).click()
  await page.getByLabel('Name').fill(name)
  for (const right of rights) await page.getByRole('checkbox', { name: right }).check()
  await page.getByRole('button', { name: 'Create the key' }).click()
  const box = page.getByRole('region', { name: 'Your new key' })
  await expect(box).toBeVisible()
  return { box, key: await box.locator('pre').innerText() }
}

test('leaving after creating a key asks whether it was copied', async ({ page, account: _, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto('/projects')
  await page.getByRole('link', { name: 'API', exact: true }).click()
  const { box, key } = await newKey(page, 'Office software')
  const question = page.getByRole('dialog', { name: 'Did you copy it?' })

  // By a link in the menu
  await page.getByRole('link', { name: 'Team' }).click()
  await expect(question).toBeVisible()
  await question.getByRole('button', { name: 'Go back and copy it' }).click()
  await expect(page).toHaveURL(/\/software$/)
  await expect(box.locator('pre')).toHaveText(key)
  // By the back button of the browser
  await page.evaluate(() => history.back())
  await expect(question).toBeVisible()
  await question.getByRole('button', { name: 'Go back and copy it' }).click()
  await expect(box.locator('pre')).toHaveText(key)
  // With "Done"
  await box.getByRole('button', { name: 'Done' }).click()
  await expect(question).toBeVisible()
  await page.keyboard.press('Escape')
  // By closing the tab
  let asked = false
  page.once('dialog', (d) => { asked = d.type() === 'beforeunload'; void d.dismiss() })
  await page.evaluate(() => { setTimeout(() => location.reload(), 0) })
  await expect.poll(() => asked).toBe(true)

  await box.getByRole('button', { name: 'Copy' }).click()
  await expect(box.getByText('Copied.')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(key)
  // Copied: nothing holds them back any more, and the key is gone.
  await page.getByRole('link', { name: 'Team' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Team' })).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('row', { name: /Office software/ })).toBeVisible()
  await expect(page.getByText(key)).toHaveCount(0)
})

test('"I have it" leaves without copying', async ({ page, account: _ }) => {
  await page.goto('/software')
  await newKey(page, 'Office software')
  await page.getByRole('link', { name: 'Team' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'I have it' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Team' })).toBeVisible()
})

test('a key works with the example of the page, is counted, and stops', async ({ page, account: _, playwright }) => {
  await page.goto('/software')
  const { key } = await newKey(page, 'Office software', ['Create projects', 'Look up addresses'])
  const example = await page.locator('pre', { hasText: 'curl' }).innerText()
  const [, url] = /(http\S+)/.exec(example)!
  const data = JSON.parse(/-d '([\s\S]+)'/.exec(example)![1]!) as object
  const outside = await playwright.request.newContext()
  const send = () => outside.post(API() + new URL(url!).pathname, {
    data, headers: { Authorization: `Bearer ${key}`, 'Idempotency-Key': 'order-1001' },
  })
  const first = await send()
  expect(first.status(), await first.text()).toBe(202)
  const id = ((await first.json()) as { id: string }).id
  expect(((await (await send()).json()) as { id: string }).id).toBe(id)

  await page.getByRole('button', { name: 'Done' }).click()
  await page.getByRole('button', { name: 'I have it' }).click()
  await page.reload()
  const row = page.getByRole('row', { name: /Office software/ })
  await expect(row).toContainText('Read projects')
  await expect(row).toContainText('Today')
  await expect(page.getByRole('img', { name: 'Calls per day for the last 30 days, 2 together' })).toBeVisible()
  await page.locator('.usage g').last().hover()
  await expect(page.locator('.usage')).toContainText('2 calls')
  await page.getByText('Show as a table').click()
  await expect(page.locator('.usage tbody tr')).toHaveCount(1)
  await page.screenshot({ path: 'test-results/ui25-api.png', fullPage: true })

  await row.getByRole('button', { name: 'Stop Office software' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Stop the key' }).click()
  await expect(row).toContainText('Stopped')
  expect((await send()).status()).toBe(401)
  await outside.dispose()
})

test('webhooks: add, test, see what went wrong, send again, switch off, remove', async ({ page, account: _ }) => {
  const host = `soft-${randomUUID().slice(0, 8)}.example`
  await fetch(`${API()}/test/website/${host}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: '{}',
  })
  const deliver = (status: number) => fetch(`${API()}/test/webhooks/${host}/${status}`, { method: 'POST' })
  await page.goto('/software')
  await page.getByLabel('Add an address').fill('http://localhost/hook')
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  await page.getByLabel('Add an address').fill(`https://${host}/hook`)
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(page.getByRole('region', { name: 'The secret of your new address' }).locator('pre')).toContainText('whsec_')
  await page.getByRole('button', { name: 'Done' }).click()
  await page.getByRole('button', { name: 'I have it' }).click()

  const address = page.getByRole('region', { name: `https://${host}/hook` })
  await address.getByRole('button', { name: 'Send test' }).click()
  await expect(address).toContainText('On its way')
  await deliver(500)
  await expect(address).toContainText('1 of 6 tries failed')
  await expect(address).toContainText('It answered 500.')
  await page.screenshot({ path: 'test-results/ui25-webhook.png', fullPage: true })
  await address.getByRole('button', { name: 'Send again' }).click()
  await expect(address).toContainText('On its way')
  await deliver(200)
  await expect(address).toContainText('Delivered')
  await address.getByRole('button', { name: 'Switch off' }).click()
  await expect(address).toContainText('Switched off')
  await expect(address.getByRole('button', { name: 'Send test' })).toHaveCount(0)
  await address.getByRole('button', { name: 'Remove' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Remove the address' }).click()
  await expect(address).toHaveCount(0)
})
