import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import { EmptyState, ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useI18n } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';

const BUCKETS = ['matched', 'mismatch', 'in_books_only', 'in_2b_only'];

function currentPeriod() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

function ImsBadge({ ims }) {
  const { t } = useI18n();
  if (!ims) return null;
  const style = ims.suggestion === 'accept' ? 'bg-leaf-100 text-leaf-800' : ims.suggestion === 'reject' ? 'bg-coral-100 text-coral-600' : 'bg-ink-100 text-ink-800';
  return (
    <p className="text-xs">
      <span className={`rounded-full px-2 py-0.5 font-semibold ${style}`}>{t(`gstr.ims.${ims.suggestion}`)}</span>
      {ims.reason ? <span className="ml-2 text-gray-700">{ims.reason}</span> : null}
    </p>
  );
}

function Row({ bucket, item }) {
  const { t } = useI18n();
  const bill = item.bill ?? (bucket === 'in_books_only' ? item : null);
  const entry = item.entry ?? null;
  const ref = bill ?? entry;
  const diffs = item.diff ? Object.entries(item.diff) : [];
  return (
    <li className="flex flex-col gap-1 card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">
          {bill?.supplier_name || ref.supplier_gstin} · {ref.bill_number}
        </span>
        <span className="font-semibold">{rupees(ref.total)}</span>
      </div>
      <p className="text-gray-700">
        {ref.supplier_gstin} · {ref.bill_date}
      </p>
      {diffs.length > 0 ? (
        <ul className="list-disc pl-5 text-gray-800">
          {diffs.map(([field, values]) => (
            <li key={field}>{t('gstr.diff', { field, books: values.books, gstr2b: values.gstr2b })}</li>
          ))}
        </ul>
      ) : null}
      {bucket === 'in_books_only' && bill && bill.credit_eligible === false ? (
        <p className="text-gray-700">{t('gstr.notEligible')}</p>
      ) : null}
      <ImsBadge ims={item.ims} />
    </li>
  );
}

function SupplierMessage({ message }) {
  const { t, language } = useI18n();
  const text = language === 'hi' ? message.message_hi : message.message_en;
  return (
    <li className="flex flex-col gap-2 card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-base font-semibold">{message.supplier_name || message.supplier_gstin}</span>
        <span className="font-bold text-coral-600">{rupees(message.credit_at_risk)}</span>
      </div>
      <p className="text-gray-700">{message.bill_numbers.join(', ')}</p>
      <pre className="whitespace-pre-wrap card font-sans">{text}</pre>
      {message.whatsapp_link_en || message.whatsapp_link_hi ? (
        <div className="flex flex-wrap gap-2">
          {message.whatsapp_link_en ? (
            <a href={message.whatsapp_link_en} target="_blank" rel="noopener noreferrer" className="btn-primary">
              {t('gstr.sendEn')}
            </a>
          ) : null}
          {message.whatsapp_link_hi ? (
            <a href={message.whatsapp_link_hi} target="_blank" rel="noopener noreferrer" className="btn-secondary">
              {t('gstr.sendHi')}
            </a>
          ) : null}
        </div>
      ) : (
        <p className="text-gray-700">{t('disputes.noPhone')}</p>
      )}
    </li>
  );
}

function UploadForm({ period }) {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const fileRef = useRef(null);
  const upload = useMutation({
    mutationFn: (file) => {
      const form = new FormData();
      form.append('period', period);
      form.append('file', file);
      return api('/gstr2b', { method: 'POST', body: form });
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['gstr2b', period] }),
  });
  const onPick = (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (file) upload.mutate(file);
  };
  return (
    <div className="flex flex-col gap-2">
      <button type="button" className="btn-primary self-start" disabled={upload.isPending} onClick={() => fileRef.current?.click()}>
        {upload.isPending ? t('gstr.uploading') : t('gstr.upload')}
      </button>
      <input
        ref={fileRef}
        type="file"
        accept=".json,.csv,application/json,text/csv"
        className="hidden"
        aria-label={t('gstr.upload')}
        onChange={onPick}
      />
      <p className="text-gray-700">{t('gstr.uploadHelp')}</p>
      {upload.error ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(upload.error.status === 422 ? 'gstr.error.file' : errorMessageKey(upload.error))}
        </p>
      ) : null}
    </div>
  );
}

// Requirements 15.16, 16.4-16.6: buckets, credit at risk, supplier messages, IMS hints.
export default function Gstr2b() {
  const { t, language } = useI18n();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const [period, setPeriod] = useState(currentPeriod);
  const validPeriod = /^\d{4}-(0[1-9]|1[0-2])$/.test(period);
  const [bucket, setBucket] = useState('mismatch');
  const matches = useQuery({
    queryKey: ['gstr2b', period],
    queryFn: () => api(`/gstr2b/${period}/matches`),
    enabled: validPeriod,
  });
  const data = matches.data;

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('more.gstr2b')}</h1>
      <p className="rounded-2xl bg-canvas p-3 font-semibold">{t('gstr.noFiling')}</p>
      <label className="flex flex-col gap-1 self-start">
        <span className="text-gray-700">{t('gstr.period')}</span>
        <input type="month" className="field" value={period} onChange={(event) => setPeriod(event.target.value)} />
      </label>
      {isOwner && validPeriod ? <UploadForm period={period} /> : <p className="text-gray-700">{t('scan.readOnly')}</p>}

      {!validPeriod ? null : matches.isPending ? (
        <LoadingState />
      ) : matches.isError ? (
        <ErrorState error={matches.error} onRetry={() => matches.refetch()} />
      ) : !data.uploaded ? (
        <EmptyState title={t('gstr.emptyTitle')} message={t('gstr.emptyMessage')} />
      ) : (
        <>
          <div className="rounded-2xl bg-cream p-4">
            <p className="text-gray-800">{t('gstr.creditAtRisk')}</p>
            <p className="font-display text-xl font-extrabold tracking-tight text-coral-600">{rupees(data.credit_at_risk)}</p>
            <p className="font-semibold">{t('tax.checkWithAccountant')}</p>
          </div>

          {data.ims_untouched_warning.applies ? (
            <div role="alert" className="rounded-2xl border border-gold-400 bg-gold-100 p-3">
              <p className="font-semibold">{t('gstr.imsWarningTitle', { count: data.ims_untouched_warning.count })}</p>
              <p>{language === 'hi' ? data.ims_untouched_warning.text_hi : data.ims_untouched_warning.text_en}</p>
            </div>
          ) : null}

          <div role="tablist" className="flex flex-wrap gap-2">
            {BUCKETS.map((name) => (
              <button
                key={name}
                type="button"
                role="tab"
                aria-selected={bucket === name}
                className={bucket === name ? 'btn-primary' : 'btn-secondary'}
                onClick={() => setBucket(name)}
              >
                {t(`gstr.bucket.${name}`)} ({data.counts[name]})
              </button>
            ))}
          </div>
          {data.buckets[bucket].length === 0 ? (
            <p className="text-gray-700">{t('gstr.bucketEmpty')}</p>
          ) : (
            <ul className="flex flex-col gap-3">
              {data.buckets[bucket].map((item, index) => (
                <Row key={`${bucket}-${index}`} bucket={bucket} item={item} />
              ))}
            </ul>
          )}

          <div className="flex flex-col gap-3">
            <h2 className="text-lg font-bold">{t('gstr.suppliers')}</h2>
            {data.supplier_messages.length === 0 ? (
              <p className="text-gray-700">{t('gstr.noSuppliers')}</p>
            ) : (
              <ul className="flex flex-col gap-3">
                {data.supplier_messages.map((message) => (
                  <SupplierMessage key={message.supplier_gstin} message={message} />
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  );
}
