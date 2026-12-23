import { defineConfig } from '@playwright/test';

// The browser check CI runs: `npm run test:smoke`. Real backend and page, a fake model (fake-llm.js), no voice service.
// `npm run test:e2e` (../playwright.config.js) stays the real-model run.
// stack.js reads the port when it loads, so this sets it first and does not import stack.js.
process.env.E2E_PORT ||= '8123';

export default defineConfig({
  testDir: '.',
  testMatch: 'smoke.check.js',
  outputDir: '../test-results/smoke',
  workers: 1,
  retries: 1,
  timeout: 2 * 60 * 1000,
  expect: { timeout: 30 * 1000 },
  reporter: [['list']],
  globalSetup: './smoke.setup.js',
  use: {
    baseURL: `http://127.0.0.1:${process.env.E2E_PORT}`,
    trace: 'retain-on-failure',
  },
});
