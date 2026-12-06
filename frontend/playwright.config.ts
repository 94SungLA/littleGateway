import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  use: {
    baseURL: process.env.LITTLEGATEWAY_TEST_URL ?? 'http://127.0.0.1:8769',
    launchOptions: process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE } : {},
    screenshot: 'only-on-failure',
  },
})
