/** @type {import('next').NextConfig} */
const rawAllowedHosts =
  process.env.TR_ALLOWED_HOSTS ||
  process.env.ALLOWED_HOSTS ||
  "localhost:3000,127.0.0.1:3000";

const allowedOrigins = rawAllowedHosts
  .split(",")
  .map((h) => h.trim())
  .filter(Boolean);

const nextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  images: {
    unoptimized: true,
  },
  experimental: {
    proxyClientMaxBodySize: "300mb",
    turbopackPluginRuntimeStrategy: "workerThreads",
    serverActions: {
      allowedOrigins,
    },
  },
};

export default nextConfig;
