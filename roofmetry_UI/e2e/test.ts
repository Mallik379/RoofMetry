import { test as base } from '@playwright/test'

export { expect } from '@playwright/test'

/** Every test opens the UI that global-setup.ts started. */
export const test = base.extend({
  baseURL: async ({}, use) => {
    await use(process.env.UI_URL)
  },
})
