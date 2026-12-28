import { describe, expect, it } from 'vitest';
import { formatINR, formatNumber } from './formatINR.js';

describe('formatINR', () => {
  it('keeps two decimals by default', () => {
    expect(formatINR('253030')).toBe('₹2,53,030.00');
    expect(formatINR('1000.5')).toBe('₹1,000.50');
  });

  it('with trim, drops decimals that are zero and keeps two digits otherwise', () => {
    expect(formatINR('1000.00', { trim: true })).toBe('₹1,000');
    expect(formatINR('1000', { trim: true })).toBe('₹1,000');
    expect(formatINR('1000.50', { trim: true })).toBe('₹1,000.50');
    expect(formatINR('1000.05', { trim: true })).toBe('₹1,000.05');
    expect(formatINR('1234567.256', { trim: true })).toBe('₹12,34,567.26');
    expect(formatINR('0.00', { trim: true })).toBe('₹0');
  });

  it('groups in the Indian system: last three digits, then pairs', () => {
    expect(formatINR('999', { trim: true })).toBe('₹999');
    expect(formatINR('1000', { trim: true })).toBe('₹1,000');
    expect(formatINR('100000', { trim: true })).toBe('₹1,00,000');
    expect(formatINR('12345678', { trim: true })).toBe('₹1,23,45,678');
  });

  it('handles negatives, numbers and empty values', () => {
    expect(formatINR('-12500.00', { trim: true })).toBe('-₹12,500');
    expect(formatINR(1180, { trim: true })).toBe('₹1,180');
    expect(formatINR(null, { trim: true })).toBe('');
    expect(formatINR('', { trim: true })).toBe('');
  });
});

describe('formatNumber', () => {
  it('has no rupee sign and shows decimals only when not zero, up to two', () => {
    expect(formatNumber('2.000')).toBe('2');
    expect(formatNumber('12.5')).toBe('12.50');
    expect(formatNumber('18.00')).toBe('18');
    expect(formatNumber('1250')).toBe('1,250');
    expect(formatNumber(null)).toBe('');
  });
});
