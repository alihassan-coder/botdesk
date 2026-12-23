import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  // The Docker image (apps/web/Dockerfile) sets BOTDESK_STANDALONE=true to get a self-contained
  // server in .next/standalone. Off otherwise, so `next start` (e2e) keeps working as before.
  output: process.env.BOTDESK_STANDALONE === "true" ? "standalone" : undefined,
  // Workspace packages ship TypeScript source; Next compiles them like the app's own files.
  transpilePackages: ["@botdesk/characters"],
  cacheComponents: true,
  partialPrefetching: true,
  // The landing page lived at /about until it moved to /, and Settings had ten pages until some were
  // joined (src/lib/settings-places.ts); old links still find them.
  async redirects() {
    return [
      { source: "/about", destination: "/", permanent: true },
      { source: "/settings/profile", destination: "/settings/you", permanent: false },
      { source: "/settings/appearance", destination: "/settings/you", permanent: false },
      { source: "/settings/organization", destination: "/settings/team", permanent: false },
      { source: "/settings/members", destination: "/settings/team", permanent: false },
    ];
  },
  // The service worker for notifications (ADR 0048): always the newest, and allowed nothing it doesn't need.
  async headers() {
    return [
      {
        source: "/sw.js",
        headers: [
          { key: "Content-Type", value: "application/javascript; charset=utf-8" },
          { key: "Cache-Control", value: "no-cache, no-store, must-revalidate" },
          { key: "Content-Security-Policy", value: "default-src 'self'; script-src 'self'" },
        ],
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
