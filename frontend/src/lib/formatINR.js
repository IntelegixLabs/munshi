// Formats money (decimal strings or numbers) as ₹ with Indian digit grouping: ₹2,53,030.00.
// Works on the decimal string so large values keep their exact digits. null/'' gives ''.
//
// Options:
//   trim   - leave out the decimals when they are all zero (₹2,53,030), but keep two digits
//            when there are paise (₹2,53,030.50). Default false: always two decimals.
//   symbol - put ₹ in front. Default true. Use false for quantities and percentages.
export function formatINR(value, { trim = false, symbol = true } = {}) {
  if (value === null || value === undefined || value === '') return '';
  const text = String(value).trim().replace(/,/g, '');
  if (!/^[-+]?(\d+\.?\d*|\.\d+)$/.test(text)) {
    const number = Number(value);
    return Number.isFinite(number) ? formatINR(number.toFixed(2), { trim, symbol }) : String(value);
  }
  const negative = text.startsWith('-');
  const unsigned = text.replace(/^[-+]/, '');
  const [intRaw, fracRaw = ''] = unsigned.split('.');
  let intPart = intRaw || '0';
  let frac = fracRaw;
  if (frac.length > 2) {
    // Round half up on the third decimal.
    const scaled = BigInt(intPart + frac.slice(0, 2).padEnd(2, '0')) + (frac[2] >= '5' ? 1n : 0n);
    const digits = scaled.toString().padStart(3, '0');
    intPart = digits.slice(0, -2);
    frac = digits.slice(-2);
  } else {
    frac = frac.padEnd(2, '0');
  }
  intPart = intPart.replace(/^0+(?=\d)/, '');
  const last3 = intPart.slice(-3);
  const rest = intPart.slice(0, -3);
  const grouped = rest ? `${rest.replace(/\B(?=(\d{2})+(?!\d))/g, ',')},${last3}` : last3;
  const isZero = /^0*$/.test(intPart) && /^0*$/.test(frac);
  const decimals = trim && /^0*$/.test(frac) ? '' : `.${frac}`;
  return `${negative && !isZero ? '-' : ''}${symbol ? '₹' : ''}${grouped}${decimals}`;
}

// Plain number (no ₹) with Indian grouping. Decimals show only when they are not zero, up to two:
// 1250 -> 1,250, 12.5 -> 12.50, 1234567.256 -> 12,34,567.26.
export function formatNumber(value) {
  return formatINR(value, { trim: true, symbol: false });
}
