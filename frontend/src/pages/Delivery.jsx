import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import DisputeCard from '../components/DisputeCard.jsx';
import { ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import { qty, rupees } from '../lib/rupees.js';

const round3 = (value) => Math.round(value * 1000) / 1000;

function Stepper({ label, value, onChange, min = 0, max = Infinity }) {
  const t = useT();
  return (
    <div className="flex items-center gap-2" role="group" aria-label={label}>
      <button
        type="button"
        className="btn-secondary min-w-14 text-xl"
        aria-label={t('delivery.less', { what: label })}
        disabled={value <= min}
        onClick={() => onChange(Math.max(min, round3(value - 1)))}
      >
        −
      </button>
      <span className="min-w-12 text-center text-xl font-bold" aria-live="polite">
        {qty(value)}
      </span>
      <button
        type="button"
        className="btn-secondary min-w-14 text-xl"
        aria-label={t('delivery.more', { what: label })}
        disabled={value >= max}
        onClick={() => onChange(Math.min(max, round3(value + 1)))}
      >
        +
      </button>
    </div>
  );
}

function DeliveryForm({ bill }) {
  const t = useT();
  const queryClient = useQueryClient();
  const [rows, setRows] = useState(() =>
    bill.lines.map((line) => ({ received: Number(line.quantity ?? 0), damaged: false, damagedQty: 1 })),
  );
  const [result, setResult] = useState(null);

  const submit = useMutation({
    mutationFn: () =>
      api(`/bills/${bill.id}/delivery`, {
        method: 'POST',
        body: {
          lines: bill.lines.map((line, index) => {
            const row = rows[index];
            return {
              bill_line_id: line.id,
              received_qty: String(row.received),
              damaged_qty: String(row.damaged ? Math.min(row.damagedQty, row.received) : 0),
            };
          }),
        },
      }),
    onSuccess: (data) => {
      setResult(data);
      queryClient.invalidateQueries({ queryKey: ['disputes'] });
    },
  });

  const setRow = (index, changes) =>
    setRows((current) => current.map((row, i) => (i === index ? { ...row, ...changes } : row)));

  if (result) {
    return <DeliveryResult result={result} />;
  }

  return (
    <div className="flex flex-col gap-4">
      <p className="text-gray-700">{t('delivery.help')}</p>
      {bill.lines.length === 0 ? <p className="text-gray-700">{t('review.noLines')}</p> : null}
      <ul className="flex flex-col gap-3">
        {bill.lines.map((line, index) => {
          const row = rows[index];
          return (
            <li key={line.id} className="flex flex-col gap-3 card">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-base font-semibold">{line.name || t('delivery.unnamedItem')}</span>
                <span className="text-gray-700">{t('delivery.billed', { qty: qty(line.quantity ?? 0), unit: line.unit ?? '' })}</span>
              </div>
              <div className="flex flex-col gap-1">
                <span className="text-gray-700">{t('delivery.received')}</span>
                <Stepper
                  label={t('delivery.received')}
                  value={row.received}
                  onChange={(received) => setRow(index, { received })}
                />
              </div>
              <label className="flex min-h-12 items-center gap-2">
                <input
                  type="checkbox"
                  className="h-6 w-6"
                  checked={row.damaged}
                  onChange={(event) => setRow(index, { damaged: event.target.checked })}
                />
                {t('delivery.damaged')}
              </label>
              {row.damaged ? (
                <div className="flex flex-col gap-1">
                  <span className="text-gray-700">{t('delivery.damagedQty')}</span>
                  <Stepper
                    label={t('delivery.damagedQty')}
                    value={Math.min(row.damagedQty, row.received)}
                    max={row.received}
                    onChange={(damagedQty) => setRow(index, { damagedQty })}
                  />
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
      {submit.isError ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(submit.error.status === 409 ? 'delivery.error.already' : errorMessageKey(submit.error))}
        </p>
      ) : null}
      <button
        type="button"
        className="btn-primary self-start"
        disabled={submit.isPending || bill.lines.length === 0}
        onClick={() => submit.mutate()}
      >
        {submit.isPending ? t('delivery.saving') : t('delivery.submit')}
      </button>
    </div>
  );
}

function DeliveryResult({ result }) {
  const t = useT();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  // Re-read so a photo added to a dispute below appears; falls back to the saved result.
  const live = useQuery({
    queryKey: ['disputes', 'bill', result.bill_id],
    queryFn: () => api(`/disputes?bill_id=${result.bill_id}`),
    initialData: result.disputes,
  });
  const disputes = live.data ?? result.disputes;

  return (
    <div className="flex flex-col gap-4">
      <p className="font-semibold text-gray-700">{t('delivery.saved')}</p>
      <div className="card">
        <p className="text-gray-700">{t('delivery.billTotal')}: {rupees(result.bill_total)}</p>
        <p className="text-gray-700">{t('delivery.disputeTotal')}: {rupees(result.dispute_total)}</p>
        <p className="mt-1 text-xl font-bold">
          {t('delivery.suggestedPay')}: {rupees(result.suggested_pay)}
        </p>
        <p className="text-gray-700">{t('delivery.suggestedHint')}</p>
      </div>
      {disputes.length === 0 ? (
        <p className="text-gray-700">{t('delivery.noDisputes')}</p>
      ) : (
        <>
          <h2 className="text-base font-semibold">{t('delivery.debitNotes')}</h2>
          <ul className="flex flex-col gap-3">
            {disputes.map((dispute) => (
              <DisputeCard key={dispute.id} dispute={dispute} isOwner={isOwner} />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

export default function Delivery() {
  const t = useT();
  const { id } = useParams();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const bill = useQuery({ queryKey: ['bill', Number(id)], queryFn: () => api(`/bills/${id}`) });

  return (
    <section className="flex flex-col gap-4">
      <Link to="/scan" className="text-gray-700 underline">
        {t('delivery.back')}
      </Link>
      <h1 className="text-xl font-bold tracking-tight">{t('delivery.title', { id })}</h1>
      {bill.isPending ? (
        <LoadingState />
      ) : bill.isError ? (
        <ErrorState error={bill.error} onRetry={() => bill.refetch()} />
      ) : bill.data.status !== 'posted' ? (
        <p className="text-gray-700">{t('delivery.notPosted')}</p>
      ) : !isOwner ? (
        <p className="text-gray-700">{t('scan.readOnly')}</p>
      ) : (
        <DeliveryForm bill={bill.data} />
      )}
    </section>
  );
}
