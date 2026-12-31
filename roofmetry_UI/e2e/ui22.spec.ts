import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { requestPage, sendRequest } from './requests.ts'
import { expect, test } from './test.ts'

/** The website of the customer, on this computer. */
async function website(domain: string, line?: string) {
  const answer = await fetch(`${process.env.API_URL}/test/website/${domain}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ line }),
  })
  if (!answer.ok) throw new Error(await answer.text())
}

test('the request page: copy, change the address, close and open', async ({ page, account: _, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto('/request-page')
  const box = page.getByRole('region', { name: 'Your page' })
  const slug = `alder-${randomUUID().slice(0, 8)}`
  await box.getByRole('button', { name: 'Change the address' }).click()
  await box.getByRole('textbox').fill('Alder Roofing!')
  await box.getByRole('button', { name: 'Save the address' }).click()
  await expect(box.getByRole('alert')).toContainText('small letters, digits and hyphens')
  await box.getByRole('textbox').fill(slug)
  await box.getByRole('button', { name: 'Save the address' }).click()
  await expect(box.locator('.address')).toContainText(`/r/${slug}`)
  await box.getByRole('button', { name: 'Copy' }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(new RegExp(`^http.*/r/${slug}$`))
  await expect(box.getByRole('link', { name: 'Preview' })).toHaveAttribute('target', '_blank')

  const status = async () => (await page.request.get(`${process.env.UI_URL}/r/${slug}`)).status()
  expect(await status()).toBe(200)
  await box.getByRole('switch', { name: 'The page is open' }).click()
  await expect(box.getByRole('link', { name: 'Preview' })).toHaveCount(0)
  expect(await status()).toBe(404)
  await box.getByRole('switch', { name: 'The page is open' }).click()
  await expect(box.getByRole('link', { name: 'Preview' })).toBeVisible()
})

test('a website that is not proved says exactly which step is missing', async ({ page, account: _ }) => {
  const domain = `shop-${randomUUID().slice(0, 8)}.example`
  await page.goto('/request-page')
  await page.getByLabel('Add a website').fill('not a website')
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Enter the address of the website')
  await page.getByLabel('Add a website').fill(`https://www.${domain}/contact`)
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  const row = page.getByRole('row', { name: new RegExp(domain) })
  await expect(row).toContainText('Not proved yet')
  const steps = page.getByRole('region', { name: `To finish ${domain}` })
  await expect(steps.getByRole('status').first()).toContainText('Put the file roof-verify.txt into the folder .well-known')
  const check = () => steps.getByRole('button', { name: 'Check again' }).click()

  await website(domain) // it answers, but without the file
  await check()
  await expect(steps).toContainText(`The file roof-verify.txt was not found in the folder .well-known on ${domain}.`)
  await website(domain, 'something else')
  await check()
  await expect(steps).toContainText('does not hold the right line')
  await page.screenshot({ path: 'test-results/ui22-page.png', fullPage: true })
  const [file] = await Promise.all([
    page.waitForEvent('download'), steps.getByRole('button', { name: 'Download the file' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('roof-verify.txt')
  await website(domain, (await readFile(await file.path(), 'utf8')).trim())
  await check()
  await expect(row).toContainText('Working')
  await expect(steps).toHaveCount(0)
  await expect(page.locator('pre').first()).toContainText('data-key="pk_')
  const [plugin] = await Promise.all([
    page.waitForEvent('download'), page.getByRole('link', { name: 'Download the plugin' }).click(),
  ])
  expect(plugin.suggestedFilename()).toBe('roof-measurement.zip')

  await row.getByRole('button', { name: `Remove ${domain}` }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Remove the website' }).click()
  await expect(row).toHaveCount(0)
})

test('prices: wrong amounts are explained, and new requests get the new price', async ({ page, account: _ }) => {
  const { key } = await requestPage(page.request, { products: ['roof'], prices: { roof: 3000 } })
  await sendRequest(page.request, key)
  await page.goto('/prices')
  await expect(page.getByLabel('Price: Roof', { exact: true })).toHaveValue('30')
  await page.getByRole('checkbox', { name: 'Gutters' }).check()
  await page.getByLabel('Price: Gutters').fill('12,5')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Type an amount such as 30 or 30.50')).toBeVisible()
  await page.getByLabel('Price: Gutters').fill('12.50')
  await page.getByLabel('Price: Roof', { exact: true }).fill('42')
  await page.getByLabel('Currency').selectOption('EUR')
  await page.getByRole('switch', { name: 'Customers may download reports' }).check()
  await page.getByLabel('Email for new requests').fill('office@alder.example')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Saved. It counts for new requests.')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui22-prices.png', fullPage: true })
  await sendRequest(page.request, key, { products: ['roof', 'gutter'], contact_name: 'Lee Park' })
  await page.goto('/requests')
  await expect(page.getByRole('row', { name: /Lee Park/ })).toContainText('€54.50')
  await expect(page.getByRole('row', { name: /Dana Whitlock/ })).toContainText('$30')
})

test('what the company cannot switch on yet says why', async ({ page, account: _ }) => {
  await page.goto('/prices')
  await expect(page.getByRole('switch', { name: 'Send results without a check' })).toBeDisabled()
  await expect(page.getByText('compared with roofs measured by hand')).toBeVisible()
  await page.getByRole('switch', { name: 'Customers pay first' }).check()
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('alert')).toContainText('Connect an account for payments first.')
  await expect(page.getByRole('link', { name: 'Connect an account' })).toHaveAttribute('href', '/settings/billing')
  await page.getByRole('switch', { name: 'Customers pay first' }).uncheck()
  await page.getByRole('checkbox', { name: 'Roof', exact: true }).uncheck()
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Choose at least one product besides the drawing.')).toBeVisible()
})
