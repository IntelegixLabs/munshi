// Build-time settings from frontend/.env (see frontend/.env.example). Vite only exposes names that
// start with VITE_, and everything here is public in the browser: never put a secret in them.

export const DEFAULT_APP_NAME = 'Munshi';

// The product name shown in the page title, the installed app and the English headings.
export const APP_NAME = (import.meta.env.VITE_APP_NAME || '').trim() || DEFAULT_APP_NAME;

// The backend address, for example http://localhost:8000 or https://api.example.com.
// In development the Vite dev server forwards /api to this address (see vite.config.js), so the
// browser keeps calling the same origin and needs no CORS. In a production build there is no dev
// server, so the app calls this address directly and the backend CORS_ORIGINS must allow the site.
// A trailing slash, and a trailing /api/v1, are ignored.
export function normaliseApiOrigin(value) {
  return String(value ?? '')
    .trim()
    .replace(/\/+$/, '')
    .replace(/\/api\/v1$/, '');
}

export const API_ORIGIN = import.meta.env.DEV ? '' : normaliseApiOrigin(import.meta.env.VITE_API_URL);
