import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'e2e',
  outputDir: 'test-results',
  globalSetup: './e2e/global-setup.ts',
  fullyParallel: true,
  workers: 3,
  retries: 0,
  forbidOnly: true,
  timeout: 60_000,
  // A page may load slowly while other programs keep the computer busy.
  expect: { timeout: 10_000 },
  reporter: 'list',
  use: { actionTimeout: 10_000, channel: 'chrome', viewport: { width: 1440, height: 900 }, screenshot: 'only-on-failure' },
})
