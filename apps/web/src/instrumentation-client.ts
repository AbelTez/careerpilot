import * as Sentry from "@sentry/nextjs";

const dsn = process.env.NEXT_PUBLIC_SENTRY_DSN || process.env.SENTRY_DSN;

if (dsn) {
  Sentry.init({
    dsn,
    tracesSampleRate: 0.1,
  });
}

// Only re-export the navigation hook when this SDK version actually provides
// it: @sentry/nextjs 11 does not, and exporting `undefined` makes Next.js read
// `.length` off the hook and fail to load instrumentation.
export const onRouterTransitionStart =
  typeof Sentry.captureRouterTransitionStart === "function"
    ? Sentry.captureRouterTransitionStart
    : undefined;
