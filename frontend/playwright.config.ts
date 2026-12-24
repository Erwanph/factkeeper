import { defineConfig, devices } from "@playwright/test";
import { WEB } from "./e2e/stack";

// These tests start their own stack in Docker, with an empty database. Nothing is mocked.
export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/start-stack.ts",
  // One at a time, because some tests stop containers that the others need.
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  reporter: process.env.CI ? [["github"], ["list"]] : "list",
  use: {
    ...devices["Desktop Chrome"],
    // The Chrome that is already installed, on a laptop and on GitHub's runners alike.
    channel: "chrome",
    baseURL: WEB,
    trace: "retain-on-failure",
  },
});
