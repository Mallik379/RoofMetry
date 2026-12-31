import { readFile } from 'node:fs/promises'
import type { APIRequestContext, Page } from '@playwright/test'
import { GABLE, getProject, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const picture = (name: string, buffer: Buffer) => ({ name, mimeType: 'image/png', buffer })

/** A confirmed roof: every edge was looked at. */
async function confirmed(page: Page, request: APIRequestContext) {
  const id = await makeProject(request, png(900, 700, () => [110, 170, 80]), { address: '18 Alder Lane' })
  const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
  const keys = ['c1|c2', 'c2|c3', 'c3|c4', 'c1|c4', 'c3|c5', 'c5|c6', 'c4|c6']
  await saveOutline(page, id, {
    ...GABLE,
    sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })),
    edge_notes: Object.fromEntries(keys.map((k) => [k, { type: null, review: 'confirmed' }])),
  })
  const { revision } = await getProject(page, id)
  const answer = await request.post(`/api/projects/${id}/confirm`, { data: { revision } })
  expect(answer.ok()).toBe(true)
  return id
}

test('the branding is saved, the preview follows while typing, and the menu has the new name', async ({
  page, account: _,
}) => {
  await page.goto('/branding')
  const cover = page.getByRole('figure', { name: 'Your next reports look like this' })
  await page.getByLabel('Company name').fill('Alder Roofing')
  await expect(cover.getByText('Alder Roofing')).toBeVisible()
  await page.getByLabel('Contact line').fill('555 0142, office@alder.example')
  await expect(cover.getByText('555 0142, office@alder.example')).toBeVisible()
  await page.getByRole('button', { name: 'Green' }).click()
  await expect(cover.getByText('ROOF REPORT')).toHaveCSS('background-color', 'rgb(20, 83, 45)')
  await expect(cover.getByText('ROOF REPORT')).toHaveCSS('color', 'rgb(255, 255, 255)')

  await page.getByLabel('Colour').fill('#ffe100')
  await expect(page.getByText(/too light for white text/)).toBeVisible()
  await expect(cover.getByText('ROOF REPORT')).toHaveCSS('color', 'rgb(0, 0, 0)')
  await page.getByLabel('Colour').fill('green')
  await page.getByLabel('Shingles per square').fill('three')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Type a colour such as #14532d.')).toBeVisible()
  await expect(page.getByText('Type a number above 0, up to 20.', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Green' }).click()
  await expect(page.getByText(/too light for white text/)).toHaveCount(0)
  await page.getByLabel('Shingles per square').fill('4')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByText('Saved. Reports you make from now on look like this.')).toBeVisible()
  await expect(page.getByRole('banner').getByText('Alder Roofing')).toBeVisible()

  await page.reload()
  await expect(page.getByLabel('Company name')).toHaveValue('Alder Roofing')
  await expect(page.getByLabel('Colour')).toHaveValue('#14532d')
  await expect(page.getByLabel('Shingles per square')).toHaveValue('4')
  await expect(page.getByLabel('Ice and water barrier per roll')).toHaveValue('66.7')
})

test('a logo is shown on the cover, a wrong file is refused, and it can be removed', async ({
  page, account: _,
}) => {
  await page.goto('/branding')
  const cover = page.getByRole('figure', { name: 'Your next reports look like this' })
  await page.getByLabel('Choose a picture').setInputFiles(picture('l.png', Buffer.from('<svg/>')))
  await expect(page.getByRole('alert')).toHaveText('Choose a picture: PNG, JPEG or WebP.')
  await page.getByLabel('Choose a picture').setInputFiles(picture('l.png', png(300, 100, () => [31, 78, 121])))
  await expect(page.getByText('The logo is saved.')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
  const logo = cover.getByRole('img', { name: /^Logo of/ })
  await expect.poll(() => logo.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBe(300)
  await page.screenshot({ path: 'test-results/ui16-branding.png', fullPage: true })
  await page.getByRole('button', { name: 'Remove the logo' }).click()
  await expect(page.getByText('The logo is removed.')).toBeVisible()
  await expect(logo).toHaveCount(0)
})

test('choose products and waste, and download the roof for other programs', async ({
  page, account: _,
}) => {
  const id = await confirmed(page, page.request)
  const gutters = await page.request.put(`/api/projects/${id}/takeoffs/gutter`, { data: {} })
  expect(gutters.ok()).toBe(true)
  await page.goto(`/projects/${id}?step=report`)
  const report = page.getByRole('complementary', { name: 'Report' })
  await expect(report.getByRole('checkbox')).toHaveCount(2)
  await expect(report.getByLabel('Highlight waste')).toHaveValue('10')
  await report.getByLabel('Highlight waste').selectOption('15%')
  const make = report.getByRole('button', { name: 'Make PDF report' })
  await report.getByLabel('Roof', { exact: true }).uncheck()
  await report.getByLabel('Gutters').uncheck()
  await expect(make).toBeDisabled()
  await report.getByLabel('Roof', { exact: true }).check()
  const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/reports'))
  await make.click()
  expect((await sent).postDataJSON()).toMatchObject({ product: 'roof', waste_pct: 15 })
  const versions = report.getByRole('region', { name: 'Versions' }).getByRole('listitem')
  await expect(versions).toHaveCount(1)
  await report.getByLabel('Gutters').check()
  await make.click()
  await expect(versions).toHaveCount(3)
  await expect(report.getByText('Gutters report 1', { exact: true })).toBeVisible()
  await expect(report.getByText(/Made again/)).toBeVisible()
  await expect(report.getByText(/out of date/)).toHaveCount(0)
  await page.screenshot({ path: 'test-results/ui16-report.png' })

  // An uploaded picture has no place on the earth, so there is no GeoJSON.
  await expect(report.getByRole('link', { name: 'GeoJSON' })).toHaveCount(0)
  for (const [name, start] of [['CSV', '\uFEFFAddress,18 Alder Lane'], ['JSON', '{'], ['DXF', '  0']]) {
    const [file] = await Promise.all([
      page.waitForEvent('download'),
      report.getByRole('link', { name, exact: true }).click(),
    ])
    expect(file.suggestedFilename()).toBe(`18 Alder Lane - Roof 1.${name!.toLowerCase()}`)
    expect((await readFile(await file.path(), 'utf8')).startsWith(start!)).toBe(true)
  }
})

test('a new value from the site asks for a new report', async ({ page, account: _ }) => {
  const id = await confirmed(page, page.request)
  expect((await page.request.post(`/api/projects/${id}/reports`, { data: {} })).ok()).toBe(true)
  const check = { key: 'edge:c1|c2', value: 10, unit: 'm', note: 'Tape, twice' }
  expect((await page.request.post(`/api/projects/${id}/checked-values`, { data: check })).ok()).toBe(true)
  await page.goto(`/projects/${id}?step=report`)
  const report = page.getByRole('complementary', { name: 'Report' })
  await expect(report.getByText(/new values from the site since the last report/)).toBeVisible()
  await report.getByRole('button', { name: 'Make PDF report' }).click()
  await expect(report.getByText(/\. New values from the site/)).toBeVisible()
  await expect(report.getByText(/since the last report/)).toHaveCount(0)
})
