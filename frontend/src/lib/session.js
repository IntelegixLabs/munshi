// The JWT lives in sessionStorage only, so it ends with the browser session
// (Requirement 25.10). Nothing is written to localStorage or cookies.
export const TOKEN_KEY = 'munshi.token';
export const LANGUAGE_KEY = 'munshi.language';

export const LANGUAGES = ['en', 'hi'];

function store() {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
}

export function getToken() {
  return store()?.getItem(TOKEN_KEY) || null;
}

export function setToken(token) {
  store()?.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  store()?.removeItem(TOKEN_KEY);
}

// The chosen language is remembered for the session so the login page and a
// page refresh keep it. After login, the user's stored language takes over.
export function getStoredLanguage() {
  const value = store()?.getItem(LANGUAGE_KEY);
  return LANGUAGES.includes(value) ? value : 'en';
}

export function setStoredLanguage(language) {
  if (LANGUAGES.includes(language)) {
    store()?.setItem(LANGUAGE_KEY, language);
  }
}
