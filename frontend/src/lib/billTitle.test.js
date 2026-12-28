import { describe, expect, it } from 'vitest';
import { billTitle } from './billTitle.js';

const t = (key, values) => (key === 'scan.billNumber' ? `Bill #${values.id}` : key);

describe('billTitle', () => {
  it('prefers the title the person typed', () => {
    expect(billTitle({ id: 7, title: ' My March bill ', supplier_name: 'Sharma Traders' }, t)).toBe('My March bill');
  });

  it('uses the shop name read from the bill by default', () => {
    expect(billTitle({ id: 7, title: null, supplier_name: 'Sharma Traders', bill_number: 'INV-9' }, t)).toBe(
      'Sharma Traders',
    );
  });

  it('falls back to Bill #n, never to the bill number', () => {
    expect(billTitle({ id: 7, title: null, supplier_name: null, bill_number: 'INV-9' }, t)).toBe('Bill #7');
    expect(billTitle({ id: 8, title: '  ', supplier_name: '  ' }, t)).toBe('Bill #8');
  });
});
