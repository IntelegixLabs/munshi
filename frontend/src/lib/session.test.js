import { describe, expect, it } from 'vitest';
import { TOKEN_KEY, clearToken, getStoredLanguage, getToken, setStoredLanguage, setToken } from './session.js';

describe('session storage', () => {
  it('keeps the JWT in sessionStorage only', () => {
    setToken('abc.def.ghi');
    expect(getToken()).toBe('abc.def.ghi');
    expect(sessionStorage.getItem(TOKEN_KEY)).toBe('abc.def.ghi');
    expect(localStorage.length).toBe(0);
  });

  it('removes the token on clear', () => {
    setToken('abc');
    clearToken();
    expect(getToken()).toBeNull();
  });

  it('defaults to English and ignores unknown languages', () => {
    expect(getStoredLanguage()).toBe('en');
    setStoredLanguage('fr');
    expect(getStoredLanguage()).toBe('en');
    setStoredLanguage('hi');
    expect(getStoredLanguage()).toBe('hi');
  });
});
