import { freePort, startBackend, startUi } from './servers.ts'
import { expect, test } from './test.ts'

test('the menu, the title and unknown addresses', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveURL(/\/projects$/)
  await expect(page).toHaveTitle('Roofmetry')
  await expect(page.getByRole('navigation').getByRole('link')).toHaveText(['Projects'])
  await page.goto('/nowhere')
  await expect(page.getByRole('heading', { name: 'There is nothing here' })).toBeVisible()
})

test('stopping the backend shows a clear message instead of a blank page', async ({ page }) => {
  const port = await freePort()
  let backend = await startBackend(port)
  const ui = await startUi(port)
  try {
    await page.goto(`${ui.url}/status`)
    await expect(page.getByRole('status')).toHaveText('The server and its database are working.')

    await backend.stop()
    await expect(page.getByRole('status')).toContainText('The server is not answering', {
      timeout: 10_000,
    })
    await page.goto(`${ui.url}/projects`)
    const message = page.getByRole('alert')
    await expect(message).toContainText('The server is not answering')
    await expect(message).toContainText('Your saved projects are safe.')
    await page.screenshot({ path: 'test-results/ui1-not-answering.png' })

    backend = await startBackend(port)
    await page.getByRole('button', { name: 'Try again' }).click()
    await expect(page.getByRole('heading', { name: 'Projects' })).toBeVisible()
  } finally {
    await ui.stop()
    await backend.stop()
  }
})
