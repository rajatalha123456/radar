import type { NextConfig } from "next";

// In production Caddy routes /api to the backend. In development (and as a fallback) Next.js
// proxies /api itself, so the browser always talks to one origin and cookies just work.
const backend = process.env.BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
