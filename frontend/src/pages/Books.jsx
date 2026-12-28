import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { EmptyState, ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';

function currentPeriod() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

// Fetches a private file with the bearer token, then saves it through an object URL.
function DownloadButton({ path, filename, label, period }) {
  const t = useT();
  const download = useMutation({
    mutationFn: async () => {
      const blob = await api(`${path}?period=${period}`, { blob: true });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    },
  });
  return (
    <div className="flex flex-col gap-1">
      <button type="button" className="btn-secondary" disabled={download.isPending} onClick={() => download.mutate()}>
        {download.isPending ? t('books.downloading') : label}
      </button>
      {download.isError ? (
        <p role="alert" className="font-medium text-coral-600">
          {t('books.downloadError')}
        </p>
      ) : null}
    </div>
  );
}

function Breakdown({ title, rows, nameOf }) {
  const t = useT();
  if (!rows.length) return null;
  return (
    <div className="flex flex-col gap-2">
      <h2 className="text-base font-semibold">{title}</h2>
      <ul className="flex flex-col gap-2">
        {rows.map((row, index) => (
          <li key={`${nameOf(row)}-${index}`} className="flex flex-col gap-1 card">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">{nameOf(row)}</span>
              <span className="text-base font-bold">{rupees(row.total)}</span>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-gray-800">
              <span>{t('books.billCount', { count: row.bill_count })}</span>
              <span>
                {t('books.taxableValue')}: {rupees(row.taxable_value)}
              </span>
              <span>
                {t('books.totalTax')}: {rupees(row.tax)}
              </span>
              <span>
                {t('books.eligibleCredit')}: {rupees(row.eligible_credit)}
              </span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

// Requirements 17.6-17.7: monthly report and the two accountant downloads.
export default function Books() {
  const t = useT();
  const [period, setPeriod] = useState(currentPeriod);
  const validPeriod = /^\d{4}-(0[1-9]|1[0-2])$/.test(period);
  const report = useQuery({
    queryKey: ['report-month', period],
    queryFn: () => api(`/reports/month?period=${period}`),
    enabled: validPeriod,
  });

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('nav.books')}</h1>
      <label className="flex flex-col gap-1 self-start">
        <span className="text-gray-700">{t('books.period')}</span>
        <input type="month" className="field" value={period} onChange={(event) => setPeriod(event.target.value)} />
      </label>
      {!validPeriod ? null : report.isPending ? (
        <LoadingState />
      ) : report.isError ? (
        <ErrorState error={report.error} onRetry={() => report.refetch()} />
      ) : report.data.bill_count === 0 ? (
        <EmptyState title={t('books.emptyTitle')} message={t('books.emptyMessage')} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3">
            <div className="card">
              <p className="text-gray-700">{t('books.totalPurchases')}</p>
              <p className="text-lg font-bold">{rupees(report.data.total_purchases)}</p>
              <p className="text-gray-700">{t('books.billCount', { count: report.data.bill_count })}</p>
            </div>
            <div className="card">
              <p className="text-gray-700">{t('books.eligibleCredit')}</p>
              <p className="text-lg font-bold">{rupees(report.data.eligible_credit)}</p>
              <p className="text-gray-700">
                {t('books.totalTax')}: {rupees(report.data.total_tax)}
              </p>
            </div>
          </div>
          <Breakdown
            title={t('books.byRate')}
            rows={report.data.by_gst_rate}
            nameOf={(row) => t('books.rate', { rate: Number(row.gst_rate) })}
          />
          <Breakdown
            title={t('books.bySupplier')}
            rows={report.data.by_supplier}
            nameOf={(row) => row.supplier_name || t('disputes.unknownSupplier')}
          />
          <div className="flex flex-col gap-2">
            <h2 className="text-base font-semibold">{t('books.downloads')}</h2>
            <div className="flex flex-wrap gap-3">
              <DownloadButton
                path="/exports/register"
                filename={`purchase-register-${period}.csv`}
                label={t('books.downloadRegister')}
                period={period}
              />
              <DownloadButton
                path="/exports/tally"
                filename={`tally-${period}.xml`}
                label={t('books.downloadTally')}
                period={period}
              />
            </div>
          </div>
        </>
      )}
    </section>
  );
}
