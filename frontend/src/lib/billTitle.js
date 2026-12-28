// The name shown for a bill everywhere (lists, review page).
// 1. A title the person typed.
// 2. The shop name read from the bill.
// 3. "Bill #n" when neither exists. The bill number is not used: it is not a name.
export function billTitle(bill, t) {
  const typed = (bill?.title ?? '').trim();
  if (typed) return typed;
  const shop = (bill?.supplier_name ?? '').trim();
  if (shop) return shop;
  return t('scan.billNumber', { id: bill?.id });
}
