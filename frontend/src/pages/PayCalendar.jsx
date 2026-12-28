import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import { EmptyState, ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';

function RecordPayment({ item }) {
  const t = useT();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState(String(item.open_amount));
  const value = amount.trim().replace(/,/g, '');
  const valid = /^\d+(\.\d{1,2})?$/.test(value) && Number(value) > 0;
  const pay = useMutation({
    mutationFn: () => api('/payments', { method: 'POST', body: { bill_id: item.bill_id, amount: value } }),
    onSuccess: () => {
      setOpen(false);
      queryClient.invalidateQueries({ queryKey: ['pay-calendar'] });
      queryClient.invalidateQueries({ queryKey: ['actions-today'] });
    },
  });
  if (!open) {
    return (
      <button type="button" className="btn-secondary self-start" onClick={() => setOpen(true)}>
        {t('pay.record')}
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

// Requirements 19.11-19.13: unpaid bills, overdue, 180-day ITC and MSME alerts. Rules are for an accountant to confirm.
export default function PayCalendar() {
  const t = useT();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const calendar = useQuery({ queryKey: ['pay-calendar'], queryFn: () => api('/pay-calendar') });

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('more.payCalendar')}</h1>
      {!isOwner ? <p className="text-gray-700">{t('scan.readOnly')}</p> : null}
      {calendar.isPending ? (
        <LoadingState />
      ) : calendar.isError ? (
        <ErrorState error={calendar.error} onRetry={() => calendar.refetch()} />
      ) : calendar.data.items.length === 0 ? (
        <EmptyState title={t('pay.emptyTitle')} message={t('pay.emptyMessage')} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3">
            <div className="card">
              <p className="text-gray-700">{t('pay.totalOpen')}</p>
              <p className="text-lg font-bold">{rupees(calendar.data.total_open)}</p>
            </div>
            <div className="card">
              <p className="text-gray-700">{t('pay.totalOverdue', { count: calendar.data.overdue_count })}</p>
              <p className="font-display text-lg font-extrabold text-coral-600">{rupees(calendar.data.total_overdue)}</p>
            </div>
          </div>
          <ul className="flex flex-col gap-3">
            {calendar.data.items.map((item) => (
              <li key={item.bill_id} className="flex flex-col gap-2 card">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Link to={`/needs-a-look/${item.bill_id}`} className="text-base font-semibold underline">
                    {item.supplier_name || t('disputes.unknownSupplier')} · {item.bill_number}
                  </Link>
                  <span className="text-base font-bold">{rupees(item.open_amount)}</span>
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-1 text-gray-800">
                  <span>{t('pay.billTotal', { amount: rupees(item.total), paid: rupees(item.paid) })}</span>
                  {item.due_date ? <span>{t('action.due', { date: item.due_date })}</span> : null}
                  {item.overdue ? (
                    <span className="rounded-full bg-coral-100 px-2.5 py-0.5 text-xs font-semibold text-coral-600">{t('pay.overdue', { days: item.days_overdue })}</span>
                  ) : null}
                </div>
                {item.alerts.map((alert) => (
                  <div
                    key={alert.kind}
                    className={`rounded-2xl p-2 ${alert.overdue ? 'bg-coral-100' : 'bg-cream'}`}
                  >
                    <p className="font-semibold">
                      {t(`pay.alert.${alert.kind}`, { date: alert.on_date })}
                      {alert.overdue ? ` · ${t('pay.alert.passed')}` : ''}
                    </p>
                    <p className="text-gray-700">{alert.citation}</p>
                    <p className="font-semibold">{t('tax.checkWithAccountant')}</p>
                  </div>
                ))}
                {isOwner ? <RecordPayment item={item} /> : null}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
