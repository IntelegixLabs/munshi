// Web app manifest for the installable PWA (Requirement 25.8).
// vite-plugin-pwa writes it as manifest.webmanifest and links it from index.html.
export const manifest = {
  // name and short_name are set from VITE_APP_NAME in vite.config.js; these are the fallbacks.
  name: 'Munshi',
  short_name: 'Munshi',
  description: 'Patram reads. Rules check. You look only where it matters.',
  lang: 'en',
  start_url: '/',
  scope: '/',
  display: 'standalone',
  orientation: 'portrait',
  theme_color: '#0B0B45',
  background_color: '#FFF4CF',
  icons: [
    { src: 'pwa-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
    { src: 'pwa-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
    { src: 'pwa-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
  ],
};
