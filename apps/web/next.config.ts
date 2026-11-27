import { withSentryConfig } from "@sentry/nextjs/config";
import type { NextConfig } from "next";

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
