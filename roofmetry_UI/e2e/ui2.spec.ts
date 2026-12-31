import { pdf, png } from './files.ts'
import { expect, test } from './test.ts'

const photo = png(800, 600, (x, y) => (x > 200 && x < 600 && y > 150 && y < 450 ? [150, 140, 130] : [110, 140, 80]))

test('a wrong file type shows the message of the server and keeps what was typed', async ({
  page, account: _,
}) => {
  await page.goto('/projects')
  await expect(page.getByText('Measure your first roof')).toBeVisible()
  await page.getByRole('main').getByRole('link', { name: 'New project' }).click()
  await page.getByRole('radio', { name: 'Upload a photo or drawing' }).check()

  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('alert')).toHaveText('Give the project a name.')
  await page.getByLabel('Name').fill('Miller house')
  await page.getByLabel('Address', { exact: false }).and(page.getByRole('textbox')).fill('18 Alder Lane')
  await page.getByLabel('Units').selectOption('m')
  await page.getByRole('radio', { name: 'Drawing', exact: true }).check()
  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('alert')).toHaveText('Choose a photo or a drawing first.')

  // A text file that only calls itself a photo: the server looks at the content.
  const file = page.locator('input[type=file]')
  await file.setInputFiles({ name: 'roof.jpg', mimeType: 'image/jpeg', buffer: Buffer.from('hello') })
  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('alert')).toContainText('not a PDF, PNG, JPEG, WebP, TIFF or DXF')
  await expect(page.getByLabel('Name')).toHaveValue('Miller house')
  await expect(page.getByLabel('Address', { exact: false }).and(page.getByRole('textbox'))).toHaveValue('18 Alder Lane')
  await expect(page.getByLabel('Units')).toHaveValue('m')
  await expect(page.getByRole('radio', { name: 'Drawing', exact: true })).toBeChecked()
  await expect(page.getByText('roof.jpg')).toBeVisible()

  await page.getByRole('radio', { name: 'Photo', exact: true }).check()
  await expect(page.getByText('A bright, cloudy day gives the clearest borders.')).toBeVisible()
  await file.setInputFiles({ name: 'miller.png', mimeType: 'image/png', buffer: photo })
  await expect(page.getByText('800 × 600 pixels')).toBeVisible()
  await page.screenshot({ path: 'test-results/ui2-new.png' })
  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('heading', { name: 'Miller house' })).toBeVisible()
})

test('the list finds projects, and deleting asks first with the name', async ({
  page, account: _, baseURL,
}) => {
  for (const [name, address] of [['Lot 7', 'Hill Road'], ['Garage', '7 Pine Street']] as const) {
    const made = await page.request.post(`${baseURL}/api/projects`, {
      multipart: {
        name, address, source_kind: 'photo',
        file: { name: 'a.png', mimeType: 'image/png', buffer: photo },
      },
    })
    expect(made.status()).toBe(201)
  }
  await page.goto('/projects')
  const rows = page.locator('tbody tr')
  await expect(rows).toHaveCount(2)
  await expect(rows.first()).toContainText('Garage')
  await expect(rows.first()).toContainText('Draft')
  await expect(rows.first()).toContainText('Not available yet')
  await expect(rows.first()).toContainText('Today, ')
  await page.screenshot({ path: 'test-results/ui2-list.png' })
  await page.getByLabel('Search by name or address').fill('hill')
  await expect(rows).toHaveCount(1)
  await expect(rows).toContainText('Lot 7')
  await page.getByLabel('Search by name or address').fill('')

  await page.getByRole('button', { name: 'Delete Garage' }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete “Garage”?' })
  await expect(dialog.getByRole('button', { name: 'Keep it' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(rows).toHaveCount(2)
  await page.getByRole('button', { name: 'Delete Garage' }).click()
  await dialog.getByRole('button', { name: 'Delete project' }).click()
  await expect(rows).toHaveCount(1)
  await expect(rows).toContainText('Lot 7')
})

test('a dropped PDF with several pages: choose the page, and upload progress is shown', async ({
  page, account: _,
}) => {
  await page.goto('/projects/new')
  await page.getByRole('radio', { name: 'Upload a photo or drawing' }).check()
  await page.getByLabel('Name').fill('Plans')
  const bytes = pdf([[300, 300], [600, 300], [300, 600]]).toString('base64')
  const data = await page.evaluateHandle((b64) => {
    const transfer = new DataTransfer()
    const content = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))
    transfer.items.add(new File([content], 'plans.pdf', { type: 'application/pdf' }))
    return transfer
  }, bytes)
  await page.locator('.file-picker').dispatchEvent('drop', { dataTransfer: data })
  await expect(page.getByText('plans.pdf')).toBeVisible()
  await expect(page.getByRole('radio', { name: 'Drawing', exact: true })).toBeChecked()

  let go = () => {}
  const held = new Promise<void>((resolve) => (go = resolve))
  await page.route('**/api/projects', async (route) => {
    await held
    await route.continue()
  })
  await page.getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('progressbar')).toBeVisible()
  await expect(page.getByLabel('Name')).toBeDisabled()
  go()

  await expect(page.getByText('plans.pdf has 3 pages.')).toBeVisible()
  const image = page.getByRole('img', { name: /^Page/ })
  const shape = () => image.evaluate((e: HTMLImageElement) => Math.round((10 * e.naturalWidth) / e.naturalHeight))
  await expect.poll(shape).toBe(10)
  await page.getByRole('button', { name: 'Page 2', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Use page 2' })).toBeEnabled()
  await expect.poll(shape).toBe(20)
  await page.screenshot({ path: 'test-results/ui2-page.png' })
  await page.getByRole('button', { name: 'Use page 2' }).click()
  await expect(page.getByRole('heading', { name: 'Plans' })).toBeVisible()
})
