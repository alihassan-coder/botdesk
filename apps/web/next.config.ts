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
  // The landing page lived at /about until it moved to /; old links still find it.
  async redirects() {
    return [{ source: "/about", destination: "/", permanent: true }];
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
