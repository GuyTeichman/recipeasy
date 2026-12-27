/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { VitePWA } from 'vite-plugin-pwa';

// The FastAPI backend (`uv run recipeasy` in backend/). The dev server forwards /api there, so the app
// always calls same-origin paths, as it will when FastAPI serves the built files.
// RECIPEASY_API_URL points it at another backend, e.g. one on sample data beside a real one on 8000.
const backend = process.env.RECIPEASY_API_URL ?? 'http://127.0.0.1:8000';
// A regex key: only /api itself or /api/..., not a front-end path that merely starts with "/api" (/apiary).
// The browser's own Host is passed on: the server refuses a write whose Origin is not its Host, and Vite's
// default for a plain address puts the backend's there.
const proxy = { '^/api(/|$)': { target: backend, changeOrigin: false } };

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      // Our own worker (src/sw.ts), for the offline copy of recipes; the plugin adds the precache list.
      strategies: 'injectManifest',
      srcDir: 'src',
      filename: 'sw.ts',
      registerType: 'autoUpdate',
      // main.tsx registers it, so it can also start the offline copy.
      injectRegister: false,
      includeAssets: ['favicon.svg', 'favicon.ico', 'apple-touch-icon-180x180.png'],
      manifest: {
        name: 'Recipeasy',
        short_name: 'Recipeasy',
        description: 'A personal recipe database.',
        lang: 'en',
        start_url: '/',
        scope: '/',
        display: 'standalone',
        background_color: '#fff4e6',
        theme_color: '#a84129',
        // Generated from public/favicon.svg by `npm run icons` (pwa-assets.config.ts).
        icons: [
          { src: 'pwa-64x64.png', sizes: '64x64', type: 'image/png' },
          { src: 'pwa-192x192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512x512.png', sizes: '512x512', type: 'image/png' },
          {
            src: 'maskable-icon-512x512.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'maskable',
          },
        ],
      },
      injectManifest: {
        // The shell and its icons; recipes and photos are fetched into the offline copy at run time.
        globPatterns: ['**/*.{js,css,html,svg,png,ico,webmanifest}'],
      },
    }),
  ],
  server: {
    // 127.0.0.1, not localhost: matches the backend and the screenshot tool, and avoids IPv6 surprises.
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy,
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    strictPort: true,
    proxy,
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    // Styles are left out of tests, but for a sheet read as text (styles/contrast.test.ts).
    css: { include: [/\.css\?raw$/] },
    // Off unless asked for (`npm run test:coverage`, as CI's `web` job does, #371): reported, never enforced. The
    // generated API client is left out, so the numbers are about code written here.
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/api/generated/**', 'src/test/**', 'src/**/*.test.{ts,tsx}'],
      reporter: ['text-summary', 'json-summary'],
    },
  },
});
