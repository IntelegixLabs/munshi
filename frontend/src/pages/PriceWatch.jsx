import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import { EmptyState, ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';

// rupees() already trims .00, so rate() is just an alias.
const rate = rupees;

function History({ itemId }) {
  const t = useT();
  const prices = useQuery({ queryKey: ['item-prices', itemId], queryFn: () => api(`/items/${itemId}/prices`) });
  if (prices.isPending) return <LoadingState />;
  if (prices.isError) return <ErrorState error={prices.error} onRetry={() => prices.refetch()} />;
  return (
    <ul className="flex flex-col gap-1 text-gray-800">
      {prices.data.map((p) => (
        <li key={p.id} className="flex flex-wrap justify-between gap-2">
          <span>
            {p.on_date} · {p.supplier_name || t('disputes.unknownSupplier')}
            {p.bill_number ? ` · ${p.bill_number}` : ''}
          </span>
          <span className="font-semibold">{rate(p.rate)}</span>
        </li>
      ))}
    </ul>
  );
}

function SellingPrice({ change }) {
  const t = useT();
  const queryClient = useQueryClient();
  const [value, setValue] = useState(change.selling_price ? String(change.selling_price) : '');
  const text = value.trim().replace(/,/g, '');
  const valid = /^\d+(\.\d{1,2})?$/.test(text) && Number(text) > 0;
  const save = useMutation({
    mutationFn: () => api(`/items/${change.item_id}`, { method: 'PATCH', body: { selling_price: text } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['price-watch'] }),
  });
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1">
          <span className="text-gray-700">{t('price.sellingPrice')}</span>
          <input className="field" inputMode="decimal" value={value} onChange={(event) => setValue(event.target.value)} />
        </label>
        <button type="button" className="btn-secondary" disabled={!valid || save.isPending} onClick={() => save.mutate()}>
          {t('price.save')}
        </button>
      </div>
      {save.error ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(save.error.status === 422 ? 'price.error.invalid' : errorMessageKey(save.error))}
        </p>
      ) : null}
    </div>
  );
}

function ChangeCard({ change, isOwner }) {
  const t = useT();
  const [showHistory, setShowHistory] = useState(false);
  const up = change.direction === 'up';
  const unit = change.unit || '';
  const amount = rate(String(change.difference).replace(/^-/, ''));
  return (
    <li className="flex flex-col gap-2 card">
      <p className="text-base font-semibold">
        {t('price.change', { name: change.item_name, old: rate(change.previous_rate), new: rate(change.new_rate) })}
      </p>
      <p className={up ? 'font-semibold text-coral-600' : 'font-semibold text-leaf-700'}>
        {t(up ? 'price.up' : 'price.down', { amount, unit, percent: change.percent ?? '' })}
      </p>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-gray-800">
        {change.supplier_name ? <span>{t('price.supplier', { name: change.supplier_name })}</span> : null}
        {change.bill_number ? (
          <span>{t('price.bill', { number: change.bill_number, date: change.changed_on })}</span>
        ) : null}
      </div>
      {up && change.margin ? (
        <p>
          {t('price.margin', {
            price: rate(change.margin.selling_price),
            old: change.margin.old_margin_percent ?? '',
            new: change.margin.new_margin_percent ?? '',
          })}
        </p>
      ) : null}
      {up && change.suggested_selling_price ? (
        <div className="rounded-2xl bg-cream p-3">
          <p className="font-semibold">{t('price.suggested', { price: rate(change.suggested_selling_price) })}</p>
          {change.capped_at_mrp ? <p className="text-gray-700">{t('price.cappedAtMrp', { mrp: rate(change.mrp) })}</p> : null}
        </div>
      ) : null}
      {up && !change.margin ? <p className="text-gray-700">{t('price.noSellingPrice')}</p> : null}
      {isOwner && up ? <SellingPrice change={change} /> : null}
      <button type="button" className="btn-secondary self-start" onClick={() => setShowHistory((open) => !open)}>
        {t(showHistory ? 'price.hideHistory' : 'price.history')}
      </button>
      {showHistory ? <History itemId={change.item_id} /> : null}
    </li>
  );
}

// Requirement 18: rate changes per item, margin effect and a suggested selling price capped at the MRP.
export default function PriceWatch() {
  const t = useT();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const changes = useQuery({ queryKey: ['price-watch'], queryFn: () => api('/price-watch') });

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('more.priceWatch')}</h1>
      {!isOwner ? <p className="text-gray-700">{t('scan.readOnly')}</p> : null}
      {changes.isPending ? (
        <LoadingState />
      ) : changes.isError ? (
        <ErrorState error={changes.error} onRetry={() => changes.refetch()} />
      ) : changes.data.length === 0 ? (
        <EmptyState title={t('price.emptyTitle')} message={t('price.emptyMessage')} />
      ) : (
        <ul className="flex flex-col gap-3">
          {changes.data.map((change) => (
            <ChangeCard key={change.item_id} change={change} isOwner={isOwner} />
          ))}
        </ul>
      )}
    </section>
  );
}
