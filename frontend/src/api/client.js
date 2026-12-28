import { API_ORIGIN } from '../config.js';
import { clearToken, getToken } from '../lib/session.js';

// Same origin ("/api/v1") in development and when VITE_API_URL is empty; otherwise the backend
// address from frontend/.env followed by /api/v1.
export const API_BASE = `${API_ORIGIN}/api/v1`;

// The server names files with a path such as /api/v1/bills/7/file. `api()` adds API_BASE itself,
// so give it the part after /api/v1. In a production build API_BASE also carries the backend
// address, so the server's path does not start with API_BASE and must be cut at /api/v1.
export function apiPathOf(url) {
  if (API_BASE && url.startsWith(API_BASE)) return url.slice(API_BASE.length);
  const match = url.match(/^(?:https?:\/\/[^/]+)?\/api\/v1(\/.*)$/);
  return match ? match[1] : url;
}

// kind is one of: network, unauthorized, forbidden, server, client.
// The UI maps the kind to a translated message; raw server text is never shown.
export class ApiError extends Error {
  constructor(kind, status = 0, detail = null) {
    super(`API ${kind}${status ? ` (${status})` : ''}`);
    this.name = 'ApiError';
    this.kind = kind;
    this.status = status;
    this.detail = detail;
  }
}

function kindForStatus(status) {
  if (status === 401) return 'unauthorized';
  if (status === 403) return 'forbidden';
  if (status >= 500) return 'server';
  return 'client';
}

let unauthorizedHandler = null;

// AuthProvider registers a handler so an expired or rejected token signs the
// user out from anywhere in the app.
export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

// `blob: true` returns the response body as a Blob (for private files that need the token).
// A FormData body is sent as multipart; the browser sets the boundary header.
export async function api(path, { method = 'GET', body, signal, auth = true, blob = false } = {}) {
  const headers = { Accept: blob ? '*/*' : 'application/json' };
  const token = auth ? getToken() : null;
  if (token) headers.Authorization = `Bearer ${token}`;
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json';

  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error?.name === 'AbortError') throw error;
    throw new ApiError('network');
  }

  if (!response.ok) {
    let detail = null;
    try {
      detail = await response.json();
    } catch {
      detail = null;
    }
    const kind = kindForStatus(response.status);
    // A 401 on a call that carried a token means the session is no longer valid.
    if (kind === 'unauthorized' && auth && token) {
      clearToken();
      unauthorizedHandler?.();
    }
    throw new ApiError(kind, response.status, detail);
  }

  if (response.status === 204) return null;
  if (blob) {
    try {
      return await response.blob();
    } catch {
      throw new ApiError('server', response.status);
    }
  }
  try {
    return await response.json();
  } catch {
    throw new ApiError('server', response.status);
  }
}
