// UAT scenarios on TRICC FHIR exports, rendered by LHC-Forms (see ../README.md).
import { defineConfig } from "@playwright/test";

const port = Number(process.env.UAT_PORT || 4917);

export default defineConfig({
  testDir: "specs",
  timeout: 120_000,
  fullyParallel: true,
  reporter: [["list"], ["html", { open: "never" }]],
  globalSetup: "./global-setup.mjs",
  use: { baseURL: `http://127.0.0.1:${port}`, trace: "retain-on-failure" },
  webServer: {
    command: "node serve.mjs",
    url: `http://127.0.0.1:${port}/index.html`,
    reuseExistingServer: !process.env.CI,
  },
});
