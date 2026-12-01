import { defineConfig } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const apiOrigin = 'http://127.0.0.1:4301';
const frontendOrigin = 'http://127.0.0.1:4300';
const databaseDirectory = join(tmpdir(), 'nightlist-browser-' + randomUUID());

export default defineConfig({
  testDir: './tests/browser',
  workers: 1,
  metadata: { databaseDirectory },
  globalTeardown: './tests/browser/cleanup.js',
  use: {
    baseURL: frontendOrigin,
    channel: process.env.PW_BROWSER_CHANNEL || undefined,
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      command: 'node server/index.js',
      url: apiOrigin + '/api/events',
      env: { PORT: '4301', BOOKING_DB_PATH: join(databaseDirectory, 'bookings.sqlite') },
      reuseExistingServer: false,
    },
    {
      command: 'npm run frontend -- --host 127.0.0.1 --port 4300 --strictPort',
      url: frontendOrigin,
      env: { API_ORIGIN: apiOrigin },
      reuseExistingServer: false,
    },
  ],
});
