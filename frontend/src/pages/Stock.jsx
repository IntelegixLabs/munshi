import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import { EmptyState, ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';

// A quantity as the server sends it ("12.000") shown without trailing zeros.
const qty = (value) => String(Number(value));

function SaleError({ error }) {
  const t = useT();
  const shortage = error?.detail?.detail?.shortages?.[0];
  const key = error?.status === 422 ? (shortage ? null : 'stock.error.invalid') : errorMessageKey(error);
  return (
    <p role="alert" className="font-medium text-coral-600">
      {shortage ? t('stock.error.insufficient', { name: shortage.name, available: qty(shortage.available) }) : t(key)}
    </p>
  );
}

function ItemRow({ item, isOwner, onSell, selling }) {
  const t = useT();
  return (
    <li className="flex flex-col gap-2 card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-base font-semibold">{item.name}</span>
        <span className="text-base font-bold">
          {qty(item.quantity)} {item.unit || ''}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {item.low_stock ? (
          <span className="rounded-full bg-gold-100 px-2.5 py-0.5 font-semibold text-gold-600">{t('stock.low')}</span>
        ) : null}
        {item.expired ? (
          <span className="rounded-full bg-coral-100 px-2.5 py-0.5 font-semibold text-coral-600">
            {t('stock.expired', { date: item.expiry })}
          </span>
        ) : item.near_expiry ? (
          <span className="rounded-full bg-gold-100 px-2.5 py-0.5 font-semibold text-gold-600">
            {t('stock.nearExpiry', { date: item.expiry })}
          </span>
        ) : item.expiry ? (
          <span className="text-gray-700">{t('stock.expiry', { date: item.expiry })}</span>
        ) : null}
        {item.reorder_level !== null ? (
          <span className="text-gray-700">{t('stock.reorderLevel', { level: qty(item.reorder_level) })}</span>
        ) : null}
      </div>
      {isOwner ? (
        <div className="flex flex-wrap gap-2">
          {[1, 5].map((n) => (
            <button
              key={n}
              type="button"
              className="btn-secondary"
              disabled={selling || Number(item.quantity) < n}
              onClick={() => onSell(item.item_id, n)}
            >
              {t('stock.sell', { count: n })}
            </button>
          ))}
        </div>
      ) : null}
    </li>
  );
}

function ReorderList({ groups }) {
  const t = useT();
  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-lg font-bold">{t('stock.reorder')}</h2>
      {groups.length === 0 ? (
        <p className="text-gray-700">{t('stock.reorderEmpty')}</p>
      ) : (
        groups.map((group) => (
          <div key={group.party_id ?? 'none'} className="flex flex-col gap-2 card">
            <p className="text-base font-semibold">{group.supplier_name || t('stock.noSupplier')}</p>
            <ul className="flex flex-col gap-1">
              {group.items.map((row) => (
                <li key={row.item_id} className="flex flex-wrap justify-between gap-2">
                  <span>{row.name}</span>
                  <span className="text-gray-800">
                    {t('stock.orderQty', { qty: qty(row.suggested_qty), unit: row.unit || '', have: qty(row.quantity) })}
                  </span>
                </li>
              ))}
            </ul>
            {group.whatsapp_url ? (
              <a className="btn-primary self-start" href={group.whatsapp_url} target="_blank" rel="noreferrer">
                {t('stock.sendWhatsapp')}
              </a>
            ) : (
              <p className="text-gray-700">{t('stock.noPhone')}</p>
            )}
          </div>
        ))
      )}
    </div>
  );
}

function AliasProposals({ proposals, isOwner }) {
  const t = useT();
  const queryClient = useQueryClient();
  const [hidden, setHidden] = useState([]);
  const confirm = useMutation({
    mutationFn: (p) => api('/items/aliases/confirm', { method: 'POST', body: { name: p.name, item_id: p.suggested_item_id } }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['alias-proposals'] });
      queryClient.invalidateQueries({ queryKey: ['stock'] });
    },
  });
  const shown = proposals.filter((p) => !hidden.includes(p.name));
  if (shown.length === 0) return null;
  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-lg font-bold">{t('stock.aliases')}</h2>
      {shown.map((p) => (
        <div key={p.name} className="flex flex-col gap-2 rounded-2xl bg-cream p-4">
          <p>{t('stock.aliasAsk', { name: p.name, item: p.suggested_item_name })}</p>
          {isOwner ? (
            <div className="flex flex-wrap gap-2">
              <button type="button" className="btn-primary" disabled={confirm.isPending} onClick={() => confirm.mutate(p)}>
                {t('stock.aliasYes')}
              </button>
              <button type="button" className="btn-secondary" onClick={() => setHidden([...hidden, p.name])}>
                {t('stock.aliasNo')}
              </button>
            </div>
          ) : null}
        </div>
      ))}
      {confirm.error ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(errorMessageKey(confirm.error))}
        </p>
      ) : null}
    </div>
  );
}

// Requirement 21: stock on hand, quick sales, low-stock and expiry flags, reorder list per supplier.
export default function Stock() {
  const t = useT();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const queryClient = useQueryClient();
  const stock = useQuery({ queryKey: ['stock'], queryFn: () => api('/stock') });
  const reorder = useQuery({ queryKey: ['reorder'], queryFn: () => api('/reorder') });
  const proposals = useQuery({ queryKey: ['alias-proposals'], queryFn: () => api('/items/aliases/proposals') });
  const sell = useMutation({
    mutationFn: ({ itemId, count }) =>
      api('/stock/sales', { method: 'POST', body: { lines: [{ item_id: itemId, qty: String(count) }] } }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['stock'] });
      queryClient.invalidateQueries({ queryKey: ['reorder'] });
    },
  });

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('more.stock')}</h1>
      {!isOwner ? <p className="text-gray-700">{t('scan.readOnly')}</p> : null}
      {stock.isPending ? (
        <LoadingState />
      ) : stock.isError ? (
        <ErrorState error={stock.error} onRetry={() => stock.refetch()} />
      ) : stock.data.items.length === 0 ? (
        <EmptyState title={t('stock.emptyTitle')} message={t('stock.emptyMessage')} />
      ) : (
        <>
          {sell.error ? <SaleError error={sell.error} /> : null}
          <ul className="flex flex-col gap-3">
            {stock.data.items.map((item) => (
              <ItemRow
                key={item.item_id}
                item={item}
                isOwner={isOwner}
                selling={sell.isPending}
                onSell={(itemId, count) => sell.mutate({ itemId, count })}
              />
            ))}
          </ul>
          {proposals.data ? <AliasProposals proposals={proposals.data.proposals} isOwner={isOwner} /> : null}
          {reorder.isPending ? (
            <LoadingState />
          ) : reorder.isError ? (
            <ErrorState error={reorder.error} onRetry={() => reorder.refetch()} />
          ) : (
            <ReorderList groups={reorder.data.groups} />
          )}
        </>
      )}
    </section>
  );
}
