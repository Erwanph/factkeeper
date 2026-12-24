import { defineConfig, devices } from "@playwright/test";

// These tests use the stack that `docker compose up` started. Nothing is mocked.
export default defineConfig({
  testDir: "e2e",
  // One at a time, because some tests stop containers that the others need.
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["github"], ["list"]] : "list",
  use: {
    ...devices["Desktop Chrome"],
    // The Chrome that is already installed, on a laptop and on GitHub's runners alike.
    channel: "chrome",
    baseURL: process.env.FACTKEEPER_WEB_URL ?? "http://127.0.0.1:3100",
    trace: "retain-on-failure",
  },
});
