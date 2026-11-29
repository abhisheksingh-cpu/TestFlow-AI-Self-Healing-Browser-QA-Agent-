/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // `NEXT_EXPORT=1 npm run build` writes plain static files to out/, which the API serves in the Docker image.
  ...(process.env.NEXT_EXPORT ? { output: "export" } : {}),
};

export default nextConfig;
