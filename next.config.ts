import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    if (process.env.NODE_ENV === "development") {
      return [
        {
          source: "/api/extract",
          destination: "http://127.0.0.1:8001/api/extract",
        },
        {
          source: "/api/download",
          destination: "http://127.0.0.1:8001/api/download",
        },
      ];
    }
    return [];
  },
};

export default nextConfig;
