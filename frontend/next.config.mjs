/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // StaticFiles(html=True) serves exported route folders through their index.html files.
  // Keep this enabled only for the Docker static-export build.
  ...(process.env.NEXT_EXPORT ? { output: "export", trailingSlash: true } : {}),
};

export default nextConfig;
