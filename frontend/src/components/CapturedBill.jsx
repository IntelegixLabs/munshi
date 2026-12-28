import { Link } from 'react-router-dom';
import { Check, LoaderCircle, X } from 'lucide-react';
import { useT } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';
import { ErrorState } from './StateViews.jsx';
import StatusBadge from './StatusBadge.jsx';

// The three screens that follow taking a photo. Each one fills the camera screen.

// 1. The photo, with Reject (take it again) and Continue (send it to the server).
export function PreviewStep({ url, errors, onReject, onContinue }) {
  const t = useT();
  return (
    <div className="absolute inset-0 z-40 flex flex-col bg-black text-white">
      <img src={url} alt={t('scan.previewLabel')} className="min-h-0 flex-1 object-contain" />
      {errors ? (
        <div role="alert" className="mx-4 rounded-2xl bg-white p-3 text-ink">
          {errors}
        </div>
      ) : null}
      <div className="flex gap-3 p-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
        <button
          type="button"
          onClick={onReject}
          className="flex min-h-12 flex-1 items-center justify-center gap-2 rounded-2xl border border-white/40 text-base font-semibold"
        >
          <X size={22} aria-hidden="true" />
          {t('scan.rejectPhoto')}
        </button>
        <button
          type="button"
          onClick={onContinue}
          className="flex min-h-12 flex-1 items-center justify-center gap-2 rounded-2xl bg-leaf-400 text-base font-semibold text-ink"
        >
          <Check size={22} aria-hidden="true" />
          {t('scan.continue')}
        </button>
      </div>
    </div>
  );
}

// 2. The photo under a dark backdrop, with a round loader and what is happening now.
export function ReadingStep({ url, uploading }) {
  const t = useT();
  return (
    <div className="absolute inset-0 z-40 bg-black text-white">
      <img src={url} alt={t('scan.previewLabel')} className="h-full w-full object-contain" />
      <div className="absolute inset-0 flex flex-col items-center justify-center gap-4 bg-black/70">
        <LoaderCircle size={48} className="animate-spin" aria-hidden="true" />
        <p role="status" className="text-base font-semibold">
          {uploading ? t('scan.uploading') : t('scan.reading')}
        </p>
      </div>
    </div>
  );
}

function Detail({ label, value }) {
  if (value === null || value === undefined || value === '') return null;
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-gray-100 py-2">
      <dt className="text-gray-700">{label}</dt>
      <dd className="text-right font-semibold">{value}</dd>
    </div>
  );
}

function money(value) {
  return value === null || value === undefined ? null : rupees(value);
}

// A bill is not worth keeping when reading failed, or when nothing at all was found on it.
export function isUnusable(bill) {
  if (!bill) return false;
  if (bill.status === 'failed') return true;
  const empty =
    !bill.supplier_name &&
    !bill.bill_number &&
    (bill.total === null || bill.total === undefined) &&
    (bill.lines ?? []).length === 0;
  return empty;
}

// 3. The photo on top, what was read from it below, and the action fixed at the bottom.
// A good bill ends with Continue. An unreadable one has not been saved, so it ends with
// Save anyway (keep it) or Retake (drop it).
export function ResultStep({
  url,
  bill,
  title,
  onTitleChange,
  busy,
  saveFailed,
  onContinue,
  onSaveAnyway,
  onRetake,
}) {
  const t = useT();
  const data = bill.data;
  const unusable = isUnusable(data);
  const defaultName = data ? t('scan.billNumber', { id: data.id }) : '';

  return (
    <div className="absolute inset-0 z-40 flex flex-col bg-white text-ink">
      <div className="h-2/5 shrink-0 bg-black">
        <img src={url} alt={t('scan.previewLabel')} className="h-full w-full object-contain" />
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-4 pb-40">
        {bill.isError ? (
          <ErrorState error={bill.error} onRetry={() => bill.refetch()} />
        ) : data ? (
          <section aria-label={t('review.title', { id: data.id })} className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <StatusBadge status={data.status} />
            </div>

            {unusable ? (
              <p role="status" className="rounded-2xl bg-canvas p-3">
                {t('scan.unreadable')}
              </p>
            ) : null}
            {data.status === 'needs_review' && !unusable ? (
              <p>{t('scan.needsReviewHint', { count: data.failed_checks.length })}</p>
            ) : null}

            <div className="flex flex-col gap-1">
              <label htmlFor="bill-title" className="font-semibold">
                {t('scan.titleLabel')}
              </label>
              <input
                id="bill-title"
                type="text"
                value={title}
                maxLength={120}
                placeholder={defaultName}
                aria-describedby="bill-title-hint"
                onChange={(event) => onTitleChange(event.target.value)}
                className="field w-full"
              />
              <p id="bill-title-hint" className="text-xs text-gray-600">
                {t('scan.titleHint')}
              </p>
            </div>

            {!unusable ? (
              <dl>
                <Detail label={t('field.supplier_name')} value={data.supplier_name} />
                <Detail label={t('field.bill_number')} value={data.bill_number} />
                <Detail label={t('field.bill_date')} value={data.bill_date} />
                <Detail label={t('field.taxable_value')} value={money(data.taxable_value)} />
                <Detail label={t('field.cgst')} value={money(data.cgst)} />
                <Detail label={t('field.sgst')} value={money(data.sgst)} />
                <Detail label={t('field.igst')} value={money(data.igst)} />
                <Detail label={t('field.total')} value={money(data.total)} />
                <Detail label={t('review.lines')} value={data.lines.length > 0 ? data.lines.length : null} />
              </dl>
            ) : null}
            {data.status === 'needs_review' && !unusable ? (
              <Link to={`/needs-a-look/${data.id}`} className="btn-secondary">
                {t('scan.review')}
              </Link>
            ) : null}
            {saveFailed ? (
              <p role="alert" className="font-semibold text-coral-600">
                {t('scan.saveFailed')}
              </p>
            ) : null}
          </section>
        ) : null}
      </div>
      <div className="absolute inset-x-0 bottom-0 flex gap-3 border-t border-gray-200 bg-white p-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
        <button type="button" className="btn-secondary flex-1 px-3" disabled={busy} onClick={onRetake}>
          {t('scan.retake')}
        </button>
        <button
          type="button"
          className="btn-primary flex-1 px-3"
          disabled={busy}
          onClick={unusable ? onSaveAnyway : onContinue}
        >
          {unusable ? t('scan.saveAnyway') : t('scan.continue')}
        </button>
      </div>
    </div>
  );
}
