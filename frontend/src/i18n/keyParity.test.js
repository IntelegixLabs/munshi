import { describe, expect, it } from 'vitest';
import * as fc from 'fast-check';
import en from './en.json';
import hi from './hi.json';
import { translate } from './index.jsx';

// Feature: munshi-app, Property 60: Translation key parity
// Validates: Requirements 25.3

const enKeys = Object.keys(en);
const hiKeys = Object.keys(hi);

const placeholders = (text) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
const isNonEmpty = (value) => typeof value === 'string' && value.trim().length > 0;

describe('Property 60: Translation key parity', () => {
  it('both catalogs have the same key set', () => {
    expect(enKeys.length).toBeGreaterThan(0);
    expect([...hiKeys].sort()).toEqual([...enKeys].sort());
  });

  it('for any English key, Hindi has a non-empty value for the same key', () => {
    fc.assert(
      fc.property(fc.constantFrom(...enKeys), (key) => {
        expect(Object.hasOwn(hi, key)).toBe(true);
        expect(isNonEmpty(hi[key])).toBe(true);
      }),
      { numRuns: 100 },
    );
  });

  it('for any Hindi key, English has a non-empty value for the same key', () => {
    fc.assert(
      fc.property(fc.constantFrom(...hiKeys), (key) => {
        expect(Object.hasOwn(en, key)).toBe(true);
        expect(isNonEmpty(en[key])).toBe(true);
      }),
      { numRuns: 100 },
    );
  });

  it('for any key, both catalogs use the same interpolation placeholders', () => {
    fc.assert(
      fc.property(fc.constantFrom(...enKeys), (key) => {
        expect(placeholders(hi[key])).toEqual(placeholders(en[key]));
      }),
      { numRuns: 100 },
    );
  });

  it('for any key subset and language, lookup returns that language text, never the key', () => {
    fc.assert(
      fc.property(
        fc.subarray(enKeys, { minLength: 1 }),
        fc.constantFrom('en', 'hi'),
        (keys, language) => {
          const catalog = language === 'en' ? en : hi;
          for (const key of keys) {
            expect(translate(language, key)).toBe(catalog[key]);
          }
        },
      ),
      { numRuns: 100 },
    );
  });
});
