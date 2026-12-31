import { freePort, startSecondBackend, startUi } from './servers.ts'
import { expect, signUp, test } from './test.ts'

test('the menu, the title and unknown addresses', async ({ page, account }) => {
  await page.goto('/')
  await expect(page).toHaveURL(/\/projects$/)
  await expect(page).toHaveTitle('Roofmetry')
  await expect(page.getByRole('navigation').getByRole('link')).toHaveText([
    'Projects', 'Requests', 'Request page', 'Prices', 'Team', 'Branding', 'Payments', 'API', 'Your data',
  ])
  await expect(page.getByRole('banner')).toContainText(account.company)
  await page.goto('/nowhere')
  await expect(page.getByRole('heading', { name: 'There is nothing here' })).toBeVisible()
})

test('stopping the backend shows a clear message instead of a blank page', async ({ page }) => {
  const port = await freePort()
  let backend = await startSecondBackend(port)
  const ui = await startUi(port)
  try {
    const status = await page.context().newPage()
    await status.goto(`${ui.url}/status`)
    await expect(status.getByRole('status')).toHaveText('The server and its database are working.')
    await signUp(page.request, ui.url)
    await page.goto(`${ui.url}/nowhere`)
    await expect(page.getByRole('heading', { name: 'There is nothing here' })).toBeVisible()

    await backend.stop()
    await expect(status.getByRole('status')).toContainText('The server is not answering', {
      timeout: 10_000,
    })
    // Inside the open app, and when the app is opened anew.
    const message = page.getByRole('alert')
    await page.getByRole('link', { name: 'Go to your projects' }).click()
    await expect(message).toContainText('The server is not answering')
    await page.reload()
    await expect(message).toContainText('The server is not answering')
    await expect(message).toContainText('Your saved projects are safe.')
    await page.screenshot({ path: 'test-results/ui1-not-answering.png' })

    backend = await startSecondBackend(port)
    await page.getByRole('button', { name: 'Try again' }).click()
    await expect(page.getByRole('heading', { name: 'Projects', exact: true })).toBeVisible()
  } finally {
    await page.context().close() // open connections would keep the servers waiting
    await ui.stop()
    await backend.stop()
  }
})
