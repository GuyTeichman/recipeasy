/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { VitePWA } from 'vite-plugin-pwa';

// The FastAPI backend (`uv run recipeasy` in backend/). The dev server forwards /api there, so the app
// always calls same-origin paths, as it will when FastAPI serves the built files.
const backend = 'http://127.0.0.1:8000';
// A regex key: only /api itself or /api/..., not a front-end path that merely starts with "/api" (/apiary).
const proxy = { '^/api(/|$)': backend };

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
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
        theme_color: '#b5482f',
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
      workbox: {
        // Backend paths (the API and FastAPI's schema and docs pages) are never answered with the cached
        // app shell; offline data is a later decision (#9).
        navigateFallbackDenylist: [/^\/api(\/|$)/, /^\/(docs|redoc|openapi\.json)(\/|$)/],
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
  },
});
