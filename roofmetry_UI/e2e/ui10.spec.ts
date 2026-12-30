import type { Page } from '@playwright/test'
import { clickAt } from './editor.ts'
import { png } from './files.ts'
import { expect, prepare, test } from './test.ts'

/** Every address the browser asks for; none may leave this computer. */
function listen(page: Page): string[] {
  const outside: string[] = []
  page.on('request', (r) => {
    const { protocol, hostname } = new URL(r.url())
    if (protocol.startsWith('http') && hostname !== '127.0.0.1') outside.push(r.url())
  })
  return outside
}

async function find(page: Page, address: string) {
  await page.goto('/projects/new')
  await expect(page.getByRole('radio', { name: 'Find by address' })).toBeChecked()
  await page.getByLabel('Address of the roof').fill(address)
  await page.getByLabel('Address of the roof').press('Enter')
}

const next = (page: Page) => page.getByRole('button', { name: 'Next, pick the building' }).click()

async function start(page: Page): Promise<string> {
  await page.getByRole('button', { name: 'Measure this building' }).click()
  await page.waitForURL(/projects\/[0-9a-f-]{36}$/)
  return /[0-9a-f-]{36}$/.exec(page.url())![0]
}

test('the normal way: address, building, leaving during the preparation, first drawing', async ({
  page, account: _,
}) => {
  const outside = listen(page)
  let searches = 0
  page.on('request', (r) => void (r.url().includes('/address/search') && searches++))
  await page.goto('/projects/new')
  await page.getByLabel('Address of the roof').pressSequentially('12 E Sample St, Lexington, KY')
  expect(searches).toBe(0)
  await page.getByRole('button', { name: 'Find' }).click()
  await expect(page.getByText('2 places match')).toBeVisible()
  await expect(page.getByText('Exact address')).toHaveCount(2)
  await page.getByLabel('Project name').fill('Miller house')
  await page.screenshot({ path: 'test-results/ui10-find.png' })
  await next(page)

  await expect(page.getByRole('heading', { name: 'Is this the right building?' })).toBeVisible()
  const radio = (name: string) => page.getByRole('radio', { name })
  await expect(radio('Building 1 At the address')).toBeChecked()
  await page.screenshot({ path: 'test-results/ui10-pick.png' })
  const link = page.getByRole('link', { name: 'Open in Google Maps' })
  await expect(link).toHaveAttribute('href',
    'https://www.google.com/maps/@?api=1&map_action=map&center=38.05%2C-84.5&zoom=20&basemap=satellite')
  await expect(link).toHaveAttribute('target', '_blank')
  await expect(link).toHaveAttribute('rel', 'noopener noreferrer')
  // The neighbour lies 28 m to the right and 4 m up, at 7.5 pixels per metre.
  await clickAt(page, 600 + 28 * 7.5, 600 - 4 * 7.5)
  await expect(radio('Building 2 69 ft away')).toBeChecked()
  await radio('Building 2').press('ArrowUp')
  await expect(radio('Building 1')).toBeChecked()

  const id = await start(page)
  await expect(page.getByText('waiting for its turn')).toBeVisible()
  await prepare(id, { stop_before: 'heights', photos: { 2025: 'clear', 2023: 'half_black' } })
  await expect(page.getByText('2 photos found, from 2023 to 2025')).toBeVisible()
  await expect(page.locator('li[aria-current=step]')).toContainText('Reading roof heights')
  await expect(page.getByRole('img', { name: 'The photo of this roof' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui10-preparing.png' })

  await page.getByRole('link', { name: 'Back to projects' }).click()
  const row = page.getByRole('row', { name: /Miller house/ })
  await expect(row).toContainText('Preparing')
  await row.getByRole('link').click()
  await expect(page.locator('li[aria-current=step]')).toContainText('Reading roof heights')
  await prepare(id)
  await expect(page.getByRole('heading', { name: 'Drawn by the app' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'A 4 corners' })).toBeVisible()
  await page.goto('/projects')
  await expect(row).toContainText('Draft')
  expect(outside).toEqual([])
})

test('a rough match chooses no building by itself, and a building without outline is clicked', async ({
  page, account: _,
}) => {
  await find(page, '99 E Sample St, Lexington, KY')
  await expect(page.getByText('This is near the address. Pick the right building in the next step.')).toBeVisible()
  await next(page)
  await expect(page.getByRole('heading', { name: 'Which building is it?' })).toBeVisible()
  await expect(page.getByRole('radio', { checked: true })).toHaveCount(0)
  const measure = page.getByRole('button', { name: 'Measure this building' })
  await expect(measure).toBeDisabled()
  await page.getByRole('radio', { name: 'Building 2' }).check()
  await expect(measure).toBeEnabled()

  await page.getByRole('button', { name: 'My building has no outline' }).click()
  await expect(measure).toBeDisabled()
  await clickAt(page, 700, 500)
  await expect(page.getByText('The middle is marked.')).toBeVisible()
  await start(page)
  await expect(page.getByRole('heading', { name: '99 E Sample St', exact: true })).toBeVisible()
})

test('a place without photos offers the upload with name and address filled in', async ({
  page, account: _,
}) => {
  await find(page, '5 E Sample St, Lakeview')
  await page.getByLabel('Project name').fill('Harbor house')
  await next(page)
  await expect(page.getByRole('heading', { name: 'There is no free photo of this place' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui10-no-photo.png' })
  await page.getByRole('button', { name: 'Upload a photo or drawing' }).click()
  await expect(page.getByLabel('Name', { exact: true })).toHaveValue('Harbor house')
  await expect(page.getByRole('textbox', { name: /^Address/ })).toHaveValue('5 E Sample St, Lakeview, KY 40507')
  await page.locator('input[type=file]').setInputFiles({
    name: 'own.png', mimeType: 'image/png', buffer: png(800, 600, () => [110, 140, 80]),
  })
  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('heading', { name: 'Harbor house' })).toBeVisible()
})

test('a source that is down is never called "nothing here", and can be tried again', async ({
  page, account: _,
}) => {
  const down = 'A map service we need is not answering right now.'
  await find(page, '13 E Sample St')
  await expect(page.getByRole('alert')).toContainText(down)
  await find(page, '404 E Sample St')
  await expect(page.getByRole('alert')).toContainText('This address was not found.')
  await find(page, 'Sample St')
  await expect(page.getByRole('alert')).toContainText('Start with the house number')
  await find(page, '7 E Sample St, Stormville')
  await next(page)
  await expect(page.getByRole('alert')).toContainText('The aerial photo server for Montana is not answering right now.')
  await expect(page.getByText('There is no free photo')).toHaveCount(0)
  await page.screenshot({ path: 'test-results/ui10-down.png' })
  await page.getByRole('button', { name: 'Try again' }).click()
  await page.getByRole('button', { name: 'Upload a photo or drawing' }).click()
  await expect(page.getByRole('textbox', { name: /^Address/ })).toHaveValue('7 E Sample St, Stormville, KY 40507')
  await page.getByRole('radio', { name: 'Find by address' }).check()

  // Down while preparing: first the photos, then the heights.
  await find(page, '12 E Sample St, Lexington, KY')
  await next(page)
  const id = await start(page)
  await prepare(id, { photos_down: true })
  await expect(page.getByRole('alert')).toContainText('The photo sources could not be reached right now.')
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByText('waiting for its turn')).toBeVisible()
  await prepare(id, { heights: 'down' })
  await expect(page.getByRole('alert')).toContainText('the roof heights could not be read right now')
  await page.screenshot({ path: 'test-results/ui10-failed.png' })
  await page.goto('/projects')
  await expect(page.getByRole('row', { name: /12 E Sample St/ })).toContainText('Not prepared')
  await page.goto(`/projects/${id}`)
  await page.getByRole('button', { name: 'Go on and draw it yourself' }).click()
  await expect(page.getByRole('heading', { name: 'Draw each roof section' })).toBeVisible()
})

test('a place without a good photo shows the rough one last, and says why', async ({
  page, account: _,
}) => {
  await find(page, '6 E Sample St, Plainville')
  await next(page)
  await expect(page.getByText('There is no detailed free photo of this place.')).toBeVisible()
  await expect(page.getByText('not answering right now')).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Upload your own photo instead' })).toBeVisible()
  await page.screenshot({ path: 'test-results/ui10-last.png' })
  await find(page, '12 E Sample St, Lexington, KY')
  await next(page)
  await expect(page.getByText('Detailed aerial photo found.')).toBeVisible()
  await expect(page.getByText('This is only a rough photo.')).toHaveCount(0)
})

test('while the photo server is down, a rough photo is enough to pick the building', async ({
  page, account: _,
}) => {
  await find(page, '8 E Sample St, Cloudville')
  await next(page)
  await expect(page.getByText('This is only a rough photo.')).toBeVisible()
  await expect(page.getByText('The photo server for this area is not answering right now')).toBeVisible()
  await expect(page.getByText('Fake national imagery')).toBeVisible()
  await page.getByRole('application').click()
  await expect(page.getByText('The middle is marked.')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui10-rough.png' })
  const id = await start(page)
  await prepare(id, { photos_down: true })
  await expect(page.getByRole('alert')).toContainText('The photo sources could not be reached right now.')
  await page.getByRole('link', { name: 'Upload a photo or drawing' }).click()
  await expect(page.getByLabel('Name', { exact: true })).toHaveValue('8 E Sample St')
  await expect(page.getByRole('textbox', { name: /^Address/ })).toHaveValue('8 E Sample St, Cloudville, KY 40507')
})
