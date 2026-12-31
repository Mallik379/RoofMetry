import type { Page } from '@playwright/test'
import { png } from './files.ts'
import { expect, makeProject, test } from './test.ts'

const work = async () => {
  const answer = await fetch(`${process.env.API_URL}/test/data`, { method: 'POST' })
  if (!answer.ok) throw new Error(await answer.text())
}
const picture = png(900, 700, () => [150, 140, 130])
const mailTo = async (email: string) =>
  (await (await fetch(`${process.env.API_URL}/test/mail/${encodeURIComponent(email)}`)).json()) as { subject: string; body: string }

/** Everything the page sends that changes something. */
function changes(page: Page) {
  const sent: string[] = []
  page.on('request', (r) => { if (r.method() !== 'GET' && r.url().includes('/api/')) sent.push(new URL(r.url()).pathname) })
  return sent
}

test('an export: its progress, the download, and the link of the email', async ({ page, account }) => {
  await makeProject(page.request, picture)
  await page.goto('/projects')
  await page.getByRole('banner').getByRole('link', { name: 'Your data' }).click()
  const part = page.getByRole('region', { name: 'Take everything with you' })
  await part.getByRole('button', { name: 'Prepare the export' }).click()
  await expect(part.getByRole('status')).toContainText('Waiting to start…')
  await expect(part.getByRole('button')).toHaveCount(0)
  await work()
  const link = part.getByRole('link', { name: 'Download' }) // it appears by itself
  await expect(link).toBeVisible()
  const [file] = await Promise.all([page.waitForEvent('download'), link.click()])
  expect(file.suggestedFilename()).toMatch(/^data \d{4}-\d\d-\d\d\.zip$/)
  await page.screenshot({ path: 'test-results/ui29-data.png', fullPage: true })

  const { body } = await mailTo(account.email)
  const path = /\/settings\/data\?export=\S+/.exec(body)![0]
  await page.goto(path)
  await expect(link).toBeVisible()
  await expect(part.getByRole('alert')).toHaveCount(0)
  await part.getByRole('button', { name: 'Prepare a new export' }).click()
  await expect(part.getByRole('status')).toContainText('Waiting to start…')
  await work()
  await expect(part.getByRole('alert')).toContainText('The export of that email does not exist any more.')
})

test('how long: says what goes now, wants the password, and saves', async ({ page, account }) => {
  await page.route('**/api/data/keep?days=90', (route) => route.fulfill({ json: { projects: 3, requests: 1 } }))
  await page.goto('/settings/data')
  const sent = changes(page)
  const part = page.getByRole('region', { name: 'How long to keep projects' })
  await expect(part.getByRole('button', { name: 'Save' })).toBeDisabled()
  await part.getByLabel('Erase projects after').selectOption({ label: '90 days' })
  await part.getByRole('button', { name: 'Save' }).click()
  const question = page.getByRole('dialog', { name: 'Erase projects after 90 days?' })
  await expect(question).toContainText('3 projects and 1 request are older than that. They are erased today.')
  await expect(question).toContainText('with its photos, drawings, reports and the customer’s details')
  await question.getByRole('button', { name: 'Leave it as it is' }).click()
  expect(sent).toEqual([])

  await part.getByLabel('Erase projects after').selectOption({ label: '2 years' })
  await part.getByRole('button', { name: 'Save' }).click()
  const other = page.getByRole('dialog', { name: 'Erase projects after 2 years?' })
  await expect(other).toContainText('nothing is erased today')
  await other.getByRole('button', { name: 'Save' }).click()
  await expect(other).toContainText('Type your password.')
  await other.getByLabel('Your password').fill('something else')
  await other.getByRole('button', { name: 'Save' }).click()
  await expect(other.getByRole('alert')).toHaveText('Your password is not right.')
  await other.getByLabel('Your password').fill(account.password)
  await other.getByRole('button', { name: 'Save' }).click()
  await expect(other).toHaveCount(0)
  await page.reload()
  await expect(part.getByLabel('Erase projects after')).toHaveValue('730')
})

test('erasing one project names what is lost first', async ({ page, account }) => {
  const id = await makeProject(page.request, picture)
  const other = await makeProject(page.request, picture, { name: 'Baker house' })
  await page.goto('/settings/data')
  const sent = changes(page)
  const part = page.getByRole('region', { name: 'Erase one project' })
  await expect(part.getByRole('button', { name: 'Erase the project' })).toBeDisabled()
  await part.getByLabel('Project').selectOption(id)
  await part.getByRole('button', { name: 'Erase the project' }).click()
  const question = page.getByRole('dialog', { name: 'Erase “Miller house”?' })
  await expect(question).toContainText('You lose its photos and drawings, the drawn roof, all measurements and reports')
  await expect(question).toContainText('exports made before are erased too')
  expect(sent).toEqual([])
  await question.getByLabel('Your password').fill(account.password)
  await question.getByRole('button', { name: 'Erase it for good' }).click()
  await expect(part.getByRole('status')).toHaveText('“Miller house” is erased.')
  expect((await page.request.get(`/api/projects/${id}`)).status()).toBe(404)
  expect((await page.request.get(`/api/projects/${other}`)).status()).toBe(200)
})

test('closing the company: what is lost, the date, and changing one’s mind', async ({ page, account }) => {
  await makeProject(page.request, picture)
  await page.goto('/settings/data')
  const sent = changes(page)
  await page.getByRole('button', { name: 'Close Alder Roofing' }).click()
  const question = page.getByRole('dialog', { name: 'Close Alder Roofing?' })
  await expect(question).toContainText('In 30 days you lose 1 project and 0 requests, with all photos, drawings, reports, customers, and the access of the whole team.')
  await page.screenshot({ path: 'test-results/ui29-close.png' })
  await page.keyboard.press('Escape')
  await expect(question).toHaveCount(0)
  expect(sent).toEqual([])

  await page.getByRole('button', { name: 'Close Alder Roofing' }).click()
  await question.getByLabel('Your password').fill(account.password)
  await question.getByRole('button', { name: 'Close Alder Roofing' }).click()
  const closed = page.getByRole('region', { name: 'The company is closed' })
  const day = new Date(Date.now() + 30 * 86_400_000).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' })
  await expect(closed).toContainText(`Everything is erased on ${day}.`)
  await expect(page.getByRole('button', { name: 'Close Alder Roofing' })).toHaveCount(0)
  expect((await mailTo(account.email)).subject).toContain('Alder Roofing will be erased on')
  await page.reload()
  await closed.getByRole('button', { name: 'Keep the company' }).click()
  await expect(closed).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Close Alder Roofing' })).toBeVisible()
  await work() // nothing is erased
  expect(((await (await page.request.get('/api/projects')).json()) as unknown[]).length).toBe(1)
})
