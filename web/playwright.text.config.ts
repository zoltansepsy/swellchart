import { defineConfig } from '@playwright/test'

import base from './playwright.config.ts'

/** The text check (`visual/text.spec.ts`): a run of its own, beside the screenshots. */
export default defineConfig({
  ...base,
  testMatch: 'text.spec.ts',
  testIgnore: [],
  // A story that fails must say why on every machine, so there is nothing to retry.
  reporter: process.env.CI
    ? [['list'], ['html', { open: 'never' }], ['./visual/text/reporter.ts']]
    : [['list'], ['./visual/text/reporter.ts']],
})
