import type { NextConfig } from "next";

// The UI is a client-rendered workspace that talks to the FastAPI backend directly,
// so component-level caching (cacheComponents) is not needed.
const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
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
