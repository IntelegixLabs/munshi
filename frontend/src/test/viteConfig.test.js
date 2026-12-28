// Phase 1 smoke test: the Vite config. Requirements 2.6 (dev server on port 5173, no
// Dockerfile) and 2.7 (/api is proxied to the backend on port 8000), plus the PWA plugin
// from the scaffold task.
import { existsSync, readdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { loadEnv } from 'vite';
import config from '../../vite.config.js';

const frontendDir = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

describe('vite.config.js', () => {
  it('serves the dev server on port 5173 and fails instead of picking another port', () => {
    expect(config.server.port).toBe(5173);
    expect(config.server.strictPort).toBe(true);
  });

  it('proxies every /api request to the backend named by VITE_API_URL (default http://localhost:8000)', () => {
    const fromEnv = loadEnv('development', process.cwd(), 'VITE_').VITE_API_URL;
    const expected = (fromEnv || 'http://localhost:8000').trim().replace(/\/+$/, '').replace(/\/api\/v1$/, '');
    const proxy = config.server.proxy;
    expect(Object.keys(proxy)).toEqual(['/api']);
    expect(proxy['/api'].target).toBe(expected);
    expect(proxy['/api'].changeOrigin).toBe(true);
  });

  it('puts VITE_APP_NAME (default Munshi) into the page title of index.html', () => {
    const appName = (loadEnv('development', process.cwd(), 'VITE_').VITE_APP_NAME || 'Munshi').trim();
    const pwa = config.plugins.flat(Infinity).filter(Boolean).find((plugin) => plugin.name === 'munshi-app-name-html');
    expect(pwa.transformIndexHtml.handler('<title>%APP_NAME%</title>')).toBe(`<title>${appName}</title>`);
  });

  it('registers the React, Tailwind and PWA plugins', () => {
    const names = config.plugins
      .flat(Infinity)
      .filter(Boolean)
      .map((plugin) => plugin.name);
    expect(names).toContain('vite-plugin-pwa');
    expect(names.some((name) => name.includes('react'))).toBe(true);
    expect(names.some((name) => name.includes('tailwindcss'))).toBe(true);
  });

  it('has no Dockerfile in the frontend folder', () => {
    expect(existsSync(resolve(frontendDir, 'vite.config.js'))).toBe(true);
    const dockerFiles = readdirSync(frontendDir).filter((name) => /^dockerfile/i.test(name));
    expect(dockerFiles).toEqual([]);
  });
});
