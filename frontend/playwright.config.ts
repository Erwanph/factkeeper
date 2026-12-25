import { defineConfig, devices } from "@playwright/test";
import { WEB } from "./e2e/stack";

// These tests start their own stack in Docker, with an empty database. Nothing is mocked.
export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/start-stack.ts",
  // One at a time, because they share a memory and a passkey, and some stop containers.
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
  projects: [
    { name: "first visit", testMatch: "first.setup.ts" },
    { name: "every day", dependencies: ["first visit"] },
  ],
});
