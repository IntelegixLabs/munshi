import { formatINR } from './formatINR.js';

// Money arrives as decimal strings. One formatter for the app: see formatINR.js.
// trim: true — whole rupees show without .00, paise show with two digits (₹118.50 not ₹118.5).
export const rupees = (value) => formatINR(value, { trim: true });
export { formatINR };

// Quantities carry up to 3 decimals; drop trailing zeros.
export function qty(value) {
  const number = Number(value);
  return Number.isFinite(number) ? String(Math.round(number * 1000) / 1000) : String(value ?? '');
}
