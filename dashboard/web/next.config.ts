import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  serverExternalPackages: ["pg"],
  // One build/render worker instead of one per CPU core: the default (11 here) runs out of RAM on low-memory
  // machines and crashes with "Jest worker encountered 2 child process exceptions, exceeding retry limit".
  experimental: {
    cpus: 1,
    workerThreads: false,
  },
};

export default nextConfig;
