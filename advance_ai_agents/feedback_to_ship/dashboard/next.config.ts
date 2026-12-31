import { join } from "node:path";
import type { NextConfig } from "next";

// The sample data sits next to this folder, in ../samples, so the build has to see one level up.
const projectRoot = join(import.meta.dirname, "..");

const config: NextConfig = {
  devIndicators: false,
  // Otherwise `next dev` writes an AGENTS.md into this folder on every start.
  agentRules: false,
  experimental: { agentUpgrade: false },
  turbopack: { root: projectRoot },
  outputFileTracingRoot: projectRoot,
};

export default config;
