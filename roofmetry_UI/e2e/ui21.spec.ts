import { planPdf, png } from './files.ts'
import { getProject } from './editor.ts'
import { requestPage, sendRequest } from './requests.ts'
import { expect, prepare, test } from './test.ts'

test('a request opens beside the list, and starting it opens the project with nothing to type', async ({
  page, account: _, context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const { key } = await requestPage(page.request)
  const follow = await sendRequest(page.request, key, { products: ['roof', 'gutter'] })
  await sendRequest(page.request, key, { contact_name: 'Lee Park' })
  await page.goto('/requests')
  const menu = page.getByRole('banner')
  await expect(menu.getByRole('link', { name: 'Requests 2 new' })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Show' }).getByRole('link')).toHaveText(
    ['All, 2', 'New, 2', 'Waiting for payment, 0', 'In work, 0', 'Done, 0'],
  )
  await page.getByRole('link', { name: 'Dana Whitlock' }).click()
  const card = page.getByRole('complementary', { name: 'Request of Dana Whitlock' })
  await expect(card).toContainText('dana@example.com')
  await expect(card).toContainText('555 0177')
  await expect(card).toContainText('Roof, gutters')
  await expect(card).toContainText('$45')
  await expect(card).toContainText('The tree at the back covers part of the roof.')
  await expect(card.getByRole('img', { name: 'Aerial photo with the building the customer chose' })).toBeVisible()
  await expect(card.getByRole('link', { name: 'Open in Google Maps' })).toHaveAttribute('rel', 'noopener noreferrer')
  await card.getByRole('button', { name: 'Copy follow link' }).click()
  await expect(card.getByText('Copied.')).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(follow)
  await page.screenshot({ path: 'test-results/ui21-requests.png' })

  await card.getByRole('button', { name: 'Start measuring' }).click()
  await page.waitForURL(/projects\/[0-9a-f-]{36}$/)
  const id = /[0-9a-f-]{36}$/.exec(page.url())![0]
  await prepare(id)
  await expect(page.getByRole('heading', { name: 'Drawn by the app' })).toBeVisible()
  const project = await getProject(page, id)
  expect(project.address).toBe('12 E Sample St, Lexington, KY 40507')
  await expect(menu.getByRole('link', { name: 'Requests 1 new' })).toBeVisible()

  await page.goto('/requests?state=in_work')
  await page.getByRole('link', { name: 'Dana Whitlock' }).click()
  await card.getByRole('link', { name: 'Open project' }).click()
  await expect(page).toHaveURL(new RegExp(id))
})

test('a drawing goes straight into the editor, and a picture can be a photo', async ({ page, account: _ }) => {
  const { key } = await requestPage(page.request)
  await sendRequest(page.request, key, { contact_name: 'Maple Homes' }, { name: 'plan-b.pdf', buffer: planPdf() })
  await sendRequest(page.request, key, { contact_name: 'Rosa Lind' }, { name: 'roof.png', buffer: png(800, 600, () => [110, 140, 80]) })
  await page.goto('/requests')
  await page.getByRole('link', { name: 'Maple Homes' }).click()
  const card = page.getByRole('complementary')
  await expect(card.getByRole('radio')).toHaveCount(0)
  const [file] = await Promise.all([
    page.waitForEvent('download'), card.getByRole('link', { name: 'plan-b.pdf' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('request.pdf') // never a name that a stranger chose
  await card.getByRole('button', { name: 'Start measuring' }).click()
  await expect(page.getByRole('heading', { name: 'We found the roof in your drawing' })).toBeVisible()

  await page.goto('/requests')
  await page.getByRole('link', { name: 'Rosa Lind' }).click()
  await page.getByRole('radio', { name: 'Photo' }).check()
  await page.getByRole('button', { name: 'Start measuring' }).click()
  await page.waitForURL(/projects\//)
  const id = /[0-9a-f-]{36}/.exec(page.url())![0]
  expect((await getProject(page, id)).image.source_kind).toBe('photo')
})

test('the link in the email opens the request; a colleague may be faster', async ({ page, account: _ }) => {
  const { key } = await requestPage(page.request)
  await sendRequest(page.request, key)
  const api = `${process.env.UI_URL}/api/requests`
  const [{ id }] = ((await (await page.request.get(api)).json()) as { requests: { id: string }[] }).requests as [{ id: string }]
  await page.goto(`/requests/${id}?state=done`) // not in the shown part of the list
  await expect(page.getByRole('complementary', { name: 'Request of Dana Whitlock' })).toBeVisible()
  const started = await (await page.request.post(`${api}/${id}/start`, { data: {} })).json()
  await page.getByRole('button', { name: 'Start measuring' }).click()
  await expect(page).toHaveURL(new RegExp(`projects/${started.id}`))
})

test('erasing names what goes, and leaves nothing of the person', async ({ page, account: _ }) => {
  const { key } = await requestPage(page.request)
  await sendRequest(page.request, key)
  await page.goto('/requests')
  await page.getByRole('link', { name: 'Dana Whitlock' }).click()
  await page.getByRole('button', { name: 'Erase' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('Their name, email, phone, note are erased for good')
  await expect(dialog.getByRole('button', { name: 'Keep it' })).toBeFocused()
  await dialog.getByRole('button', { name: 'Erase' }).click()
  await expect(page.getByRole('heading', { name: 'No requests yet' })).toBeVisible()
  await expect(page.getByText('Dana Whitlock')).toHaveCount(0)
})
