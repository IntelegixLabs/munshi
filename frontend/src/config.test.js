import { describe, expect, it } from 'vitest';
import { API_ORIGIN, APP_NAME, DEFAULT_APP_NAME, normaliseApiOrigin } from './config.js';
import { API_BASE } from './api/client.js';

describe('config', () => {
  it('has an app name even when VITE_APP_NAME is blank or missing', () => {
    expect(typeof APP_NAME).toBe('string');
    expect(APP_NAME.length).toBeGreaterThan(0);
    expect(DEFAULT_APP_NAME).toBe('Munshi');
  });

  it('turns a backend address into a bare origin', () => {
    expect(normaliseApiOrigin('http://localhost:8000')).toBe('http://localhost:8000');
    expect(normaliseApiOrigin(' https://api.example.com/ ')).toBe('https://api.example.com');
    expect(normaliseApiOrigin('https://api.example.com/api/v1/')).toBe('https://api.example.com');
    expect(normaliseApiOrigin('')).toBe('');
    expect(normaliseApiOrigin(undefined)).toBe('');
  });

  it('calls the same origin in development and tests, so the Vite proxy and the test mocks apply', () => {
    expect(API_ORIGIN).toBe('');
    expect(API_BASE).toBe('/api/v1');
  });
});
