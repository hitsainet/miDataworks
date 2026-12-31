/// <reference types="vitest/config" />
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import type { Plugin } from 'vite';

// The backend is served under /api/ (ADR-013); Socket.IO answers at /api/ws/socket.io.
// The internal emit route (/internal/...) is deliberately NOT proxied (ADR-008).
// The app version shown in the sidebar foot (src/config/version.ts): package.json is the one
// source of truth, read here rather than written into a component.
const pkg = JSON.parse(readFileSync(path.resolve(import.meta.dirname, 'package.json'), 'utf8')) as { version: string };

// Train D4 (D4-Q2, 2026-11-29): the build id the shell carries, <meta name="midataworks-build">, a
// digest of every file the build wrote (each name is content-hashed), so any change to the app
// changes it. A tab compares it with the served shell's (src/hooks/useNewVersion.ts) and offers a
// reload. A dev server writes none, and the check stays off there.
export const BUILD_META = 'midataworks-build';
function buildId(): Plugin {
  return {
    name: 'midataworks-build-id',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler(_html, ctx) {
        const names = Object.keys(ctx.bundle ?? {}).sort();
        const id = createHash('sha256').update(names.join('\n')).digest('hex').slice(0, 16);
        return [{ tag: 'meta', attrs: { name: BUILD_META, content: id }, injectTo: 'head' }];
      },
    },
  };
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), buildId()],
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  server: {
    port: 3100,
    host: '127.0.0.1',
    proxy: {
      '/api': {
        target: process.env.MIDATAWORKS_API_PROXY ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
    },
  },
  // Production drops console.log/debug/info calls (warn and error stay), in our code and in every
  // bundled dependency. Vite 8 bundles with Rolldown and minifies with Oxc, so the Vite 7
  // `esbuild.pure` option became Rolldown's `treeshake.manualPureFunctions` (Vite 8 migration
  // guide, "JavaScript Minification by Oxc"). Pinned by src/test/consoleStrip.test.ts.
  build: {
    outDir: 'dist',
    sourcemap: mode !== 'production',
    rolldownOptions: {
      treeshake: {
        manualPureFunctions: mode === 'production' ? ['console.log', 'console.debug', 'console.info'] : [],
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    // Vitest's 5 s default is a race on a busy CI machine, and a test cut off there keeps running into the next one.
    testTimeout: 30_000,
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
  },
}));
