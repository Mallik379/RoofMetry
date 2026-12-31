import type { Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { GABLE, getProject, saveOutline } from './editor.ts'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const openTab = (page: Page, name: string) =>
  page.getByRole('navigation', { name: 'Steps' }).getByRole('button', { name, exact: true }).click()

const roof = (x: number, y: number): [number, number, number] =>
  x > 200 && x < 600 && y > 200 && y < 520 ? (y < 360 ? [170, 160, 150] : [120, 112, 105]) : [110, 170, 80]

const low = { s1: ['c1', 'c2'], s2: ['c5', 'c6'] } as Record<string, string[]>
const READY = {
  ...GABLE,
  sections: GABLE.sections.map((s) => ({ ...s, pitch12: 6, low_edge: low[s.id] })),
  edge_notes: { 'c5|c6': { type: null, review: 'estimated' } },
}

test('confirm, make the PDF report, download it, and see when it is out of date', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, roof), { address: '18 Alder Lane' })
  await saveOutline(page, id, READY)
  await page.goto(`/projects/${id}`)
  await openTab(page, 'Report')
  const report = page.getByRole('complementary', { name: 'Report' })
  await expect(report.getByText('You can make the report once the roof is confirmed.')).toBeVisible()
  await expect(report.getByRole('button', { name: 'Make PDF report' })).toHaveCount(0)
  await expect(report.getByText('still missing')).toHaveCount(0) // it only has to be confirmed

  await report.getByRole('button', { name: 'Look at the results and confirm' }).click()
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 1 is confirmed')).toBeVisible()
  await page.getByRole('button', { name: 'Go to the report' }).click()
  await report.getByLabel('Prepared for (optional)').fill('Dana Reed\n352-555-0100')
  const photo = (name: string, buffer: Buffer) => ({ name, mimeType: 'image/png', buffer })
  await report.getByLabel('Add north').setInputFiles(photo('n.png', png(600, 400, roof)))
  await expect(report.getByLabel('Change north')).toBeAttached()
  await report.getByLabel('Add south').setInputFiles(photo('s.png', Buffer.from('not a picture')))
  await expect(report.getByRole('alert')).toHaveText('South: Choose a picture: PNG, JPEG or WebP.')
  await report.getByLabel('Add south').setInputFiles(photo('s.png', png(600, 400, () => [90, 120, 200])))
  await expect(report.getByRole('alert')).toHaveCount(0)
  await expect(report.getByText('Day not known')).toHaveCount(2)
  await report.getByRole('button', { name: 'Remove south' }).click()
  await expect(report.getByLabel('Add south')).toBeAttached()
  await report.getByRole('button', { name: 'Make PDF report' }).click()
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    report.getByRole('link', { name: 'Download report 1' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('18 Alder Lane - Roof Report 1.pdf')
  expect((await readFile(await file.path())).subarray(0, 5).toString()).toBe('%PDF-')
  await page.screenshot({ path: 'test-results/report.png' })
  await report.getByRole('button', { name: 'Preview report 1' }).click()
  const preview = page.getByRole('dialog', { name: 'Report 1' })
  await expect(preview.locator('iframe')).toHaveAttribute('src', /^blob:/)
  await preview.getByRole('button', { name: 'Close' }).click()
  await expect(preview).toHaveCount(0)

  const now = await getProject(page, id)
  await saveOutline(page, id, { ...now.outline, waste_pct: 15 }, now.revision)
  await page.reload()
  await openTab(page, 'Report')
  await expect(report.getByText(/that report is out of date/)).toBeVisible()
  await openTab(page, 'Results')
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 2 is confirmed')).toBeVisible()
  await openTab(page, 'Report')
  await expect(report.getByText(/Make a new one/)).toBeVisible()
  await expect(report.getByLabel('Prepared for (optional)')).toHaveValue('Dana Reed\n352-555-0100')
  await report.getByRole('button', { name: 'Make PDF report' }).click()
  await expect(report.getByRole('link', { name: /^Download report/ })).toHaveCount(2)
  await expect(report.getByText(/out of date/)).toHaveCount(0)
  await expect(report.getByText('The roof was changed, now version 2')).toBeVisible()
  await expect(report.getByText('The first one')).toBeVisible()
})

test('before the roof is confirmed, the report says what is missing and leads there', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, roof))
  await saveOutline(page, id, GABLE)
  await page.goto(`/projects/${id}`)
  await openTab(page, 'Report')
  const report = page.getByRole('complementary', { name: 'Report' })
  await expect(report.getByText(/things are still missing/)).toBeVisible()
  await expect(report.getByRole('link', { name: 'CSV' })).toHaveCount(0)
  await report.getByRole('button', { name: 'Go to Pitch' }).first().click()
  await expect(page.getByRole('complementary', { name: 'Pitch' })).toBeVisible()
})

test('a side photo can be dropped on its place, and shows the day it was taken', async ({
  page, account: _,
}) => {
  const id = await makeProject(page.request, png(900, 700, roof))
  await saveOutline(page, id, READY)
  // The day usually comes from the camera; here it is sent along.
  const stored = await page.request.put(`/api/projects/${id}/side-photos/west`, {
    multipart: {
      taken_on: '2026-12-12',
      file: { name: 'w.png', mimeType: 'image/png', buffer: png(600, 400, roof) },
    },
  })
  expect(stored.ok()).toBe(true)
  await page.goto(`/projects/${id}`)
  await openTab(page, 'Results')
  await page.getByRole('button', { name: 'Confirm measurement' }).click()
  await expect(page.getByText('Version 1 is confirmed')).toBeVisible()
  await openTab(page, 'Report')
  const report = page.getByRole('complementary', { name: 'Report' })
  await expect(report.getByText('Taken Dec 12, 2026')).toBeVisible()
  const bytes = png(600, 400, () => [90, 120, 200]).toString('base64')
  const files = await page.evaluateHandle((data) => {
    const transfer = new DataTransfer()
    const content = Uint8Array.from(atob(data), (c) => c.charCodeAt(0))
    transfer.items.add(new File([content], 'e.png', { type: 'image/png' }))
    return transfer
  }, bytes)
  await report.locator('.side', { hasText: 'Add east' }).dispatchEvent('drop', { dataTransfer: files })
  await expect(report.getByLabel('Change east')).toBeAttached()
  await page.screenshot({ path: 'test-results/ui17-sides.png' })
})
