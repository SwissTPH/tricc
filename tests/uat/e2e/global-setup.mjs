// Build the UAT projects (python -m tests.uat.build) unless UAT_SKIP_BUILD is set and a build exists.
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const repo = resolve(fileURLToPath(new URL(".", import.meta.url)), "../../..");
const index = resolve(repo, "tests/uat/.out/index.json");

export default function globalSetup() {
  if (process.env.UAT_SKIP_BUILD && existsSync(index)) return;
  if (!process.env.TRICC_UAT_DIRS) throw new Error("set TRICC_UAT_DIRS (folders holding a uat.yaml)");
  try {
    execFileSync(process.env.PYTHON || "python", ["-m", "tests.uat.build"], { cwd: repo, stdio: "inherit" });
  } catch {
    // A failed project is recorded in index.json and fails its own tests.
  }
}
