#!/usr/bin/env node
/**
 * Builds OpenSolen's custom FreeLLMAPI router entrypoint (`scripts/router/opensolen-host.ts`)
 * into a self-contained ESM bundle (`router.mjs`) via esbuild.
 *
 * Usage:
 *   node scripts/router/build-router.mjs [--outfile path/to/router.mjs]
 */
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..', '..');
const routerNodeModules = path.join(repoRoot, 'router', 'freellmapi', 'node_modules');

const args = process.argv.slice(2);
let outfile = path.join(repoRoot, 'router', 'dist', 'router.mjs');
for (let i = 0; i < args.length; i += 1) {
  if (args[i] === '--outfile' && args[i + 1]) {
    outfile = path.resolve(args[i + 1]);
    i += 1;
  }
}

const require = createRequire(import.meta.url);
let esbuild;
try {
  esbuild = require(require.resolve('esbuild', { paths: [routerNodeModules, repoRoot] }));
} catch {
  esbuild = require('esbuild');
}

const entryPoint = path.join(__dirname, 'opensolen-host.ts');

await esbuild.build({
  entryPoints: [entryPoint],
  bundle: true,
  platform: 'node',
  format: 'esm',
  target: 'node24',
  outfile,
  external: ['better-sqlite3', 'sharp'],
  nodePaths: [routerNodeModules],
  define: {
    'process.env.FREELLMAPI_COMMIT_SHA': JSON.stringify(''),
    'process.env.FREELLMAPI_INSTALL_METHOD': JSON.stringify(''),
  },
  banner: {
    js: "import { createRequire as __createRequire } from 'node:module'; const require = __createRequire(import.meta.url);",
  },
  logLevel: 'info',
});
