import type { NextConfig } from "next";

// People approve facts here. So nothing may load from another address or send anything to one, and
// no other site may put this one in a frame. Next.js needs inline scripts for pages that are built
// ahead, and eval only while developing.
const evaluated = process.env.NODE_ENV === "development" ? " 'unsafe-eval'" : "";
const POLICY = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${evaluated}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const nextConfig: NextConfig = {
  // Bundles only the files the server needs, so the container image stays small. Vercel does the same
  // in its own way.
  output: process.env.VERCEL ? undefined : "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  // Otherwise `next dev` writes an AGENTS.md of its own. CLAUDE.md says what matters.
  agentRules: false,
  experimental: { agentUpgrade: false },
  turbopack: {
    rules: { "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" } },
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: POLICY },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "same-origin" },
        ],
      },
    ];
  },
};

export default nextConfig;
