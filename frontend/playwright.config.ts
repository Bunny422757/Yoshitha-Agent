import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  use: {
    baseURL: process.env.YA_E2E_BASE_URL ?? 'http://127.0.0.1:5173',
    browserName: 'chromium',
    launchOptions: process.env.YA_E2E_BROWSER_EXECUTABLE
      ? { executablePath: process.env.YA_E2E_BROWSER_EXECUTABLE } : undefined,
  },
})
