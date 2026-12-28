import { describe, expect, it } from 'vitest';
import { apiPathOf } from './client.js';

describe('apiPathOf', () => {
  it('cuts the /api/v1 prefix the server puts on a file path', () => {
    expect(apiPathOf('/api/v1/bills/7/file')).toBe('/bills/7/file');
  });

  it('also works when the server sends a full address (production build, backend on another origin)', () => {
    expect(apiPathOf('http://localhost:8000/api/v1/bills/7/file')).toBe('/bills/7/file');
    expect(apiPathOf('https://api.example.com/api/v1/bills/7/file')).toBe('/bills/7/file');
  });

  it('leaves a path that is already relative to the API alone', () => {
    expect(apiPathOf('/bills/7/file')).toBe('/bills/7/file');
  });
});
