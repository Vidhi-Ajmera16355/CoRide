/** @type {import('next').NextConfig} */
module.exports = {
  reactStrictMode: false, // keeps the dev-mode Leaflet map from double-initialising
  eslint: { ignoreDuringBuilds: true },
  typescript: { ignoreBuildErrors: true },
};
