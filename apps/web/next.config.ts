import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { withSentryConfig } from "@sentry/nextjs/config";
import type { NextConfig } from "next";

/**
 * Load the repository-root `.env`.
 *
 * Next.js only reads `.env*` from its own project directory, but this is a
 * monorepo with a single `.env` at the root (which is what docker-compose
 * passes to every service, and what the FastAPI settings resolve explicitly).
 * Without this, every NEXT_PUBLIC_* variable is undefined under `pnpm dev`,
 * the Supabase browser client throws, and the login page cannot work.
 *
 * Values already present in the environment win, so `VAR=x pnpm dev` and CI
 * still override the file.
 */
function loadRootEnv(): void {
  const rootEnv = resolve(process.cwd(), "..", "..", ".env");
  if (!existsSync(rootEnv)) return;

  for (const rawLine of readFileSync(rootEnv, "utf8").split("\n")) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;

    const eq = line.indexOf("=");
    if (eq < 1) continue;

    const key = line.slice(0, eq).trim();
    if (!/^[A-Z0-9_]+$/.test(key)) continue;
    if (process.env[key] !== undefined) continue;

    let value = line.slice(eq + 1).trim();
    const quoted =
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"));
    if (quoted) {
      value = value.slice(1, -1);
    } else {
      // Strip a trailing ` # comment` from an unquoted value.
      const hash = value.indexOf(" #");
      if (hash !== -1) value = value.slice(0, hash).trim();
    }
    process.env[key] = value;
  }
}

loadRootEnv();

const nextConfig: NextConfig = {
  reactStrictMode: true,
};

// Without this wrapper Sentry still captures errors, but stack traces stay
// minified: it is what uploads source maps and stamps the release. Uploading
// needs SENTRY_ORG / SENTRY_PROJECT / SENTRY_AUTH_TOKEN, so it is disabled
// unless a token is present, keeping local and CI builds offline-friendly.
export default withSentryConfig(nextConfig, {
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  authToken: process.env.SENTRY_AUTH_TOKEN,
  silent: true,
  sourcemaps: {
    disable: !process.env.SENTRY_AUTH_TOKEN,
  },
});
