// Start the Playwright browser for portal filling (MCP over stdio), on Windows, macOS and Linux.
// A session fixed to one profile (TAILRD_PROFILE) gets its own browser with its own logins.
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const env = { ...process.env };
const profile = (env.TAILRD_PROFILE ?? "").trim();
if (profile) {
  if (!/^[a-z0-9-]{1,40}$/.test(profile)) {
    console.error("TAILRD_PROFILE must be a profile id (see: tailrd profile list).");
    process.exit(1);
  }
  env.PLAYWRIGHT_MCP_USER_DATA_DIR = join(homedir(), ".cache", "tailrd-browser", profile);
  mkdirSync(env.PLAYWRIGHT_MCP_USER_DATA_DIR, { recursive: true });
}
// One fixed command line: npx is a .cmd file on Windows, which only starts through a shell.
const child = spawn(
  "npx -y @playwright/mcp@latest --browser chromium --config .agents/playwright-mcp.json",
  { cwd: root, env, shell: true, stdio: "inherit" },
);
child.on("exit", (code) => process.exit(code ?? 1));
