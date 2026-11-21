/** Static export: the site is plain HTML/JS plus JSON in public/, no backend (Vercel static). */
const nextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
};

export default nextConfig;
