import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { VitePWA } from 'vite-plugin-pwa';
import { manifest } from './src/pwa/manifest.js';

// frontend/.env (see .env.example). The config file runs in Node, so it reads the file itself.
// Vite and Vitest run from the frontend folder, so process.cwd() is where .env lives.
// The same defaults live in src/config.js for the browser code.
const env = loadEnv(process.env.NODE_ENV === 'production' ? 'production' : 'development', process.cwd(), 'VITE_');
const appName = (env.VITE_APP_NAME || '').trim() || 'Munshi';
const backendOrigin =
  (env.VITE_API_URL || '').trim().replace(/\/+$/, '').replace(/\/api\/v1$/, '') || 'http://localhost:8000';

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    {
      // Puts the app name into <title>%APP_NAME%</title> in index.html.
      name: 'munshi-app-name-html',
      transformIndexHtml: { order: 'pre', handler: (html) => html.replaceAll('%APP_NAME%', appName) },
    },
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['apple-touch-icon.png'],
      manifest: { ...manifest, name: appName, short_name: appName },
      workbox: {
        // Only the app shell is cached. API responses hold private shop data,
        // so /api requests always go to the network.
        globPatterns: ['**/*.{js,css,html,png,svg,webmanifest}'],
        navigateFallback: '/index.html',
        navigateFallbackDenylist: [/^\/api\//],
        // Google Fonts CSS and font files, cached so the font also loads offline.
        runtimeCaching: [
          {
            urlPattern: /^https:\/\/fonts\.googleapis\.com\/.*/i,
            handler: 'StaleWhileRevalidate',
            options: { cacheName: 'google-fonts-css' },
          },
          {
            urlPattern: /^https:\/\/fonts\.gstatic\.com\/.*/i,
            handler: 'CacheFirst',
            options: {
              cacheName: 'google-fonts-files',
              expiration: { maxEntries: 20, maxAgeSeconds: 60 * 60 * 24 * 365 },
              cacheableResponse: { statuses: [0, 200] },
            },
          },
        ],
      },
    }),
  ],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: backendOrigin,
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.js'],
    css: false,
  },
});
