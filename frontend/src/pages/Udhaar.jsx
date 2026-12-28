import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import { EmptyState, ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';

const BANDS = ['0-30', '31-60', '61-90', '90+'];
const MONEY = /^\d+(\.\d{1,2})?$/;

function refresh(queryClient) {
  queryClient.invalidateQueries({ queryKey: ['udhaar-summary'] });
  queryClient.invalidateQueries({ queryKey: ['credit-sales'] });
  queryClient.invalidateQueries({ queryKey: ['actions-today'] });
}

function AddCreditSale() {
  const t = useT();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [partyId, setPartyId] = useState('');
  const [amount, setAmount] = useState('');
  const customers = useQuery({
    queryKey: ['parties', 'customer'],
    queryFn: () => api('/parties?kind=customer'),
    enabled: open,
  });
  const value = amount.trim().replace(/,/g, '');
  const valid = partyId !== '' && MONEY.test(value) && Number(value) > 0;
  const add = useMutation({
    mutationFn: () => api('/credit-sales', { method: 'POST', body: { party_id: Number(partyId), amount: value } }),
    onSuccess: () => {
      setOpen(false);
      setPartyId('');
      setAmount('');
      refresh(queryClient);
    },
  });
  if (!open) {
    return (
      <button type="button" className="btn-primary self-start" onClick={() => setOpen(true)}>
        {t('udhaar.add')}
      </button>
    );
  }
  return (
    <div className="flex flex-col gap-2 card">
      {customers.isError ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(errorMessageKey(customers.error))}
        </p>
      ) : customers.data && customers.data.length === 0 ? (
        <p className="text-gray-700">{t('udhaar.noCustomers')}</p>
      ) : null}
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1">
          <span className="text-gray-700">{t('udhaar.customer')}</span>
          <select className="field" value={partyId} onChange={(event) => setPartyId(event.target.value)}>
            <option value="">{t('udhaar.chooseCustomer')}</option>
            {(customers.data ?? []).map((party) => (
              <option key={party.id} value={party.id}>
                {party.name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-gray-700">{t('udhaar.amount')}</span>
          <input className="field" inputMode="decimal" value={amount} onChange={(event) => setAmount(event.target.value)} />
        </label>
        <button type="button" className="btn-primary" disabled={!valid || add.isPending} onClick={() => add.mutate()}>
          {t('udhaar.save')}
        </button>
        <button type="button" className="btn-secondary" onClick={() => setOpen(false)}>
          {t('review.cancel')}
        </button>
      </div>
      {add.error ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(add.error.status === 422 ? 'udhaar.error.invalid' : errorMessageKey(add.error))}
        </p>
      ) : null}
    </div>
  );
}

function RecordPayment({ sale }) {
  const t = useT();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState(String(sale.open_amount));
  const value = amount.trim().replace(/,/g, '');
  const valid = MONEY.test(value) && Number(value) > 0;
  const pay = useMutation({
    mutationFn: () => api(`/credit-sales/${sale.id}/payments`, { method: 'POST', body: { amount: value } }),
    onSuccess: () => {
      setOpen(false);
      refresh(queryClient);
    },
  });
  if (!open) {
    return (
      <button type="button" className="btn-secondary self-start" onClick={() => setOpen(true)}>
        {t('udhaar.record')}
      </button>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1">
          <span className="text-gray-700">{t('pay.amount')}</span>
          <input className="field" inputMode="decimal" value={amount} onChange={(event) => setAmount(event.target.value)} />
        </label>
        <button type="button" className="btn-primary" disabled={!valid || pay.isPending} onClick={() => pay.mutate()}>
          {t('pay.confirm')}
        </button>
        <button type="button" className="btn-secondary" onClick={() => setOpen(false)}>
          {t('review.cancel')}
        </button>
      </div>
      {pay.error ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(pay.error.status === 422 ? 'pay.error.invalid' : errorMessageKey(pay.error))}
        </p>
      ) : null}
    </div>
  );
}

function CustomerCard({ customer, sales, isOwner }) {
  const t = useT();
  const [showText, setShowText] = useState(false);
  const { reminder } = customer;
  return (
    <li className="flex flex-col gap-2 card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-base font-semibold">{customer.name}</span>
        <span className="text-base font-bold">{rupees(customer.open_total)}</span>
      </div>
      <div className="grid grid-cols-4 gap-2 text-center">
        {BANDS.map((band) => (
          <div key={band} className="rounded-2xl bg-cream p-2">
            <p className="text-gray-700">{t('udhaar.band', { band })}</p>
            <p className="font-semibold">{rupees(customer.bands[band])}</p>
          </div>
        ))}
      </div>
      <ul className="flex flex-col gap-2">
        {sales.map((sale) => (
          <li key={sale.id} className="flex flex-col gap-1 border-t border-gray-100 pt-2">
            <div className="flex flex-wrap justify-between gap-2 text-gray-800">
              <span>{t('udhaar.soldOn', { date: sale.sold_on, days: sale.age_days })}</span>
              <span>{t('udhaar.openOf', { open: rupees(sale.open_amount), total: rupees(sale.amount) })}</span>
            </div>
            {isOwner ? <RecordPayment sale={sale} /> : null}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-2">
        {reminder.whatsapp_link ? (
          <a href={reminder.whatsapp_link} target="_blank" rel="noopener noreferrer" className="btn-primary">
            {t('udhaar.remind')}
          </a>
        ) : (
          <span className="text-gray-700">{t('udhaar.noPhone')}</span>
        )}
        <button type="button" className="btn-secondary" onClick={() => setShowText((shown) => !shown)}>
          {t('udhaar.showText')}
        </button>
      </div>
      {showText ? <p className="whitespace-pre-line rounded-2xl bg-canvas p-3">{reminder.text}</p> : null}
    </li>
  );
}

// Requirement 20: udhaar khata. The reminder is a wa.me link; the user presses send, nothing is sent from here.
export default function Udhaar() {
  const t = useT();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const summary = useQuery({ queryKey: ['udhaar-summary'], queryFn: () => api('/credit-sales/summary') });
  const sales = useQuery({ queryKey: ['credit-sales', 'open'], queryFn: () => api('/credit-sales?open_only=true') });

  const loading = summary.isPending || sales.isPending;
  const failed = summary.isError ? summary : sales.isError ? sales : null;
  const byParty = {};
  for (const sale of sales.data ?? []) {
    (byParty[sale.party_id] ??= []).push(sale);
  }

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('more.udhaar')}</h1>
      {!isOwner ? <p className="text-gray-700">{t('scan.readOnly')}</p> : null}
      {isOwner ? <AddCreditSale /> : null}
      {loading ? (
        <LoadingState />
      ) : failed ? (
        <ErrorState
          error={failed.error}
          onRetry={() => {
            summary.refetch();
            sales.refetch();
          }}
        />
      ) : summary.data.customers.length === 0 ? (
        <EmptyState title={t('udhaar.emptyTitle')} message={t('udhaar.emptyMessage')} />
      ) : (
        <>
          <div className="card">
            <p className="text-gray-700">{t('udhaar.totalOpen')}</p>
            <p className="text-lg font-bold">{rupees(summary.data.total_open)}</p>
          </div>
          <ul className="flex flex-col gap-3">
            {summary.data.customers.map((customer) => (
              <CustomerCard
                key={customer.party_id}
                customer={customer}
                sales={byParty[customer.party_id] ?? []}
                isOwner={isOwner}
              />
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
