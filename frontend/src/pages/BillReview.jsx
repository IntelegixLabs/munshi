import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Download } from 'lucide-react';
import { api, apiPathOf } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import SourceTag from '../components/SourceTag.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { ErrorState, LoadingState, errorMessageKey } from '../components/StateViews.jsx';
import { useI18n } from '../i18n/index.jsx';
import { billTitle } from '../lib/billTitle.js';
import { formatINR, formatNumber } from '../lib/formatINR.js';

// Requirement 11: review a bill that failed one or more checks. The bill image is on top, then
// the details as text, the amounts, the items in a table, and the bill type. The owner can
// rename the bill, pick its type, then post or reject it.

const BILL_TYPES = ['tax_invoice', 'bill_of_supply', 'kacha'];

// Whole rupees show without decimals; paise show with two digits. Indian digit grouping.
const money = (value) => formatINR(value, { trim: true });

// Adds decimal strings in whole paise so 0.1 + 0.2 style errors cannot appear.
function sumMoney(...values) {
  let paise = 0;
  let any = false;
  for (const value of values) {
    if (value === null || value === undefined || value === '') continue;
    const number = Number(value);
    if (!Number.isFinite(number)) continue;
    paise += Math.round(number * 100);
    any = true;
  }
  return any ? (paise / 100).toFixed(2) : null;
}

function formatDate(value, language) {
  if (!value) return '';
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleDateString(language === 'hi' ? 'hi-IN' : 'en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

// An object URL for a Blob, released when the Blob changes or the page goes away.
function useObjectUrl(blob) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    if (!blob) {
      setUrl(null);
      return undefined;
    }
    const objectUrl = URL.createObjectURL(blob);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [blob]);
  return url;
}

const Skeleton = () => <div className="h-64 animate-pulse bg-ink-100" aria-hidden="true" />;

// The bill file is private, so it is fetched with the token and shown from an object URL.
// The server sends one picture for every bill: the photo itself, or page 1 of a PDF. The first
// page is all this screen needs, even when the PDF has more.
function BillFile({ bill, t }) {
  const picture = useQuery({
    queryKey: ['bill-preview', bill.id],
    queryFn: () => api(apiPathOf(bill.file_url).replace(/\/file$/, '/preview'), { blob: true }),
    enabled: Boolean(bill.file_url),
    staleTime: Infinity,
  });
  const src = useObjectUrl(picture.data);

  if (picture.isError) {
    return <p className="px-4 py-10 text-center text-xs text-ink-600">{t('review.imageError')}</p>;
  }
  if (!src) return <Skeleton />;
  return (
    <img
      src={src}
      alt={t('review.imageAlt', { id: bill.id })}
      className="max-h-[32rem] w-full bg-white object-contain"
    />
  );
}

// A bill that was uploaded keeps its original file. The file is private, so it is fetched with
// the token and saved from an object URL.
function DownloadFile({ bill, t }) {
  const isPdf = bill.file_kind === 'pdf';
  const download = useMutation({
    mutationFn: async () => {
      const blob = await api(apiPathOf(bill.file_url), { blob: true });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `bill-${bill.id}.${isPdf ? 'pdf' : blob.type === 'image/png' ? 'png' : 'jpg'}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  return (
    <div className="flex flex-col gap-1 border-t border-ink-100 px-4 py-3">
      <button type="button" className="btn-secondary" disabled={download.isPending} onClick={() => download.mutate()}>
        <Download aria-hidden="true" className="h-4 w-4" />
        {isPdf ? t('review.downloadPdf') : t('review.downloadFile')}
      </button>
      {download.isError ? (
        <p role="alert" className="text-xs font-medium text-coral-600">
          {t('review.downloadError')}
        </p>
      ) : null}
    </div>
  );
}

function Detail({ label, value, t }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <dt className="shrink-0 text-xs text-ink-600">{label}</dt>
      <dd className={`min-w-0 break-words text-right text-sm font-medium ${value ? 'text-ink' : 'text-ink-400'}`}>
        {value || t('review.notRead')}
      </dd>
    </div>
  );
}

// One line of the amounts card. `sub` rows hang under the row above (CGST and SGST under tax).
// `tone="good"` is for money taken off the bill, shown in green.
function AmountRow({ label, value, sub = false, flush = false, tone }) {
  return (
    <div
      className={`flex items-baseline justify-between gap-4 ${
        sub
          ? 'ml-1 border-l-2 border-leaf-200 py-1 pl-3'
          : flush
            ? 'pb-1 pt-2.5'
            : 'border-b border-ink-100 py-2.5 last:border-b-0'
      }`}
    >
      <dt className={sub ? 'text-xs text-ink-600' : 'text-sm text-ink-800'}>{label}</dt>
      <dd
        className={`whitespace-nowrap tabular-nums ${sub ? 'text-xs font-medium' : 'text-sm font-semibold'} ${
          tone === 'good' ? 'text-leaf-700' : 'text-ink'
        }`}
      >
        {value}
      </dd>
    </div>
  );
}

// A discount is money off, so it always reads as a minus, whichever way the bill printed it.
function discountText(value) {
  const number = Number(value);
  return `−${money(Math.abs(number))}`;
}

// Round off is a small plus or minus, so its sign is always shown.
function roundOffText(value) {
  const number = Number(value);
  return `${number > 0 ? '+' : '−'}${money(Math.abs(number))}`;
}

export default function BillReview() {
  const { id } = useParams();
  const queryClient = useQueryClient();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const { t, language } = useI18n();

  const bill = useQuery({
    queryKey: ['bill', id],
    queryFn: () => api(`/bills/${id}`),
    enabled: Boolean(id),
  });

  // Every change returns the whole bill, so it replaces what is on screen.
  const showBill = (data) => queryClient.setQueryData(['bill', id], data);
  const refreshLists = () => {
    queryClient.invalidateQueries({ queryKey: ['bills'] });
    queryClient.invalidateQueries({ queryKey: ['actions-today'] });
  };

  const saveTitle = useMutation({
    mutationFn: (title) => api(`/bills/${id}/title`, { method: 'PATCH', body: { title } }),
    onSuccess: (data) => {
      showBill(data);
      refreshLists();
    },
  });
  const saveType = useMutation({
    mutationFn: (billType) => api(`/bills/${id}`, { method: 'PATCH', body: { bill_type: billType } }),
    onSuccess: showBill,
  });
  // `override` is the list of failed checks the owner accepts, each with a reason. Empty when
  // every check passed.
  const approve = useMutation({
    mutationFn: (override = []) =>
      api(`/bills/${id}/post`, { method: 'POST', body: override.length ? { override } : {} }),
    onSuccess: (data) => {
      showBill(data);
      refreshLists();
      setConfirming(false);
    },
  });
  const reject = useMutation({
    mutationFn: () => api(`/bills/${id}/reject`, { method: 'POST', body: {} }),
    onSuccess: (data) => {
      showBill(data);
      refreshLists();
    },
  });

  // The title the person typed. null until they type, so the saved or detected name shows first.
  const [titleEdit, setTitleEdit] = useState(null);
  // Posting a bill that still fails checks asks the owner to accept them, with a reason.
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState('');

  if (!id || bill.isError) {
    return <ErrorState error={bill.error ?? new Error('Missing bill ID')} onRetry={() => bill.refetch()} />;
  }
  if (bill.isPending || !bill.data) return <LoadingState />;

  const b = bill.data;
  const editable = isOwner && b.status === 'needs_review';
  const titleValue = titleEdit ?? b.title ?? b.supplier_name ?? '';
  const titleChanged = titleEdit !== null && titleEdit.trim() !== (b.title ?? b.supplier_name ?? '');

  const totalTax = sumMoney(b.cgst, b.sgst, b.igst);
  // Money off, extra charges and round off, in the order they appear on a bill.
  const extras = [
    ['field.bill_discount', b.bill_discount, discountText, 'good'],
    ['field.other_charges', b.other_charges, money, undefined],
    ['field.round_off', b.round_off, roundOffText, undefined],
  ].filter(([, value]) => value !== null && value !== undefined && Number(value) !== 0);
  const taxParts = [
    ['field.cgst', b.cgst],
    ['field.sgst', b.sgst],
    ['field.igst', b.igst],
  ].filter(([, value]) => value !== null && value !== undefined && Number(value) !== 0);
  const failed = (b.check_results ?? []).filter((c) => !c.passed && !c.skipped);
  const actionError = [saveTitle, saveType, approve, reject].find((m) => m.isError)?.error;
  const duplicate = b.duplicate_of ?? actionError?.detail?.detail?.existing_bill_id ?? null;

  // Says why a post was refused, instead of the generic message.
  const errorText = (error) => {
    const detail = error?.detail?.detail;
    if (error?.status === 409 && detail?.existing_bill_id) {
      return t('review.error.conflict', { id: detail.existing_bill_id });
    }
    if (error?.status === 422 && detail?.code === 'supplier_missing') return t('review.error.supplier');
    if (error?.status === 422 && Array.isArray(detail?.failed_checks)) return t('review.error.checks');
    return t(errorMessageKey(error));
  };

  const onPost = () => {
    if (b.can_post) approve.mutate([]);
    else setConfirming(true);
  };
  const postAnyway = () => {
    const why = reason.trim();
    if (!why) return;
    approve.mutate((b.failed_checks ?? []).map((check) => ({ check, reason: why })));
  };

  return (
    <section className="flex animate-rise flex-col gap-4">
      <div className="flex flex-col gap-2">
        <h2 className="min-w-0 break-words text-lg font-bold">
          {billTitle(b, t)}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={b.status} />
          <SourceTag source={b.source} />
        </div>
      </div>

      <div className="overflow-hidden rounded-3xl bg-white shadow-card">
        <BillFile bill={b} t={t} />
        {b.source === 'upload' ? <DownloadFile bill={b} t={t} /> : null}
      </div>

      {failed.length > 0 ? (
        <div className="flex flex-col gap-2 rounded-3xl bg-gold-100 p-4">
          <h3 className="text-sm font-semibold text-gold-600">{t('review.failedChecks')}</h3>
          <ul className="flex list-disc flex-col gap-1 pl-5 text-xs text-ink-800">
            {failed.map((check) => (
              <li key={check.check}>{(language === 'hi' ? check.reason_hi : check.reason_en) || check.check}</li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="card flex flex-col gap-3">
        <h3 className="text-sm font-semibold">{t('review.details')}</h3>
        <dl className="flex flex-col gap-2">
          <Detail label={t('field.supplier_name')} value={b.supplier_name} t={t} />
          <Detail label={t('field.bill_number')} value={b.bill_number} t={t} />
          <Detail label={t('field.bill_date')} value={formatDate(b.bill_date, language)} t={t} />
          <Detail label={t('field.supplier_gstin')} value={b.supplier_gstin} t={t} />
          <Detail label={t('field.buyer_gstin')} value={b.buyer_gstin} t={t} />
        </dl>
      </div>

      <div className="card flex flex-col gap-4">
        <h3 className="text-sm font-semibold">{t('review.summary')}</h3>
        <div className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-leaf-600 to-leaf-900 px-5 py-4 text-white shadow-green">
          <span aria-hidden="true" className="absolute -right-8 -top-8 h-28 w-28 rounded-full bg-white/10" />
          <span aria-hidden="true" className="absolute -bottom-10 right-10 h-20 w-20 rounded-full bg-white/5" />
          <p className="relative text-xs font-semibold uppercase tracking-wider text-leaf-100">{t('field.total')}</p>
          <p className="relative mt-1 text-3xl font-extrabold tabular-nums tracking-tight">
            {money(b.total) || t('review.notRead')}
          </p>
        </div>
        <dl className="flex flex-col">
          <AmountRow label={t('field.taxable_value')} value={money(b.taxable_value) || t('review.notRead')} />
          {taxParts.length === 1 ? <AmountRow label={t(taxParts[0][0])} value={money(taxParts[0][1])} /> : null}
          {taxParts.length > 1 ? (
            <div className="border-b border-ink-100 pb-2.5 last:border-b-0">
              <AmountRow flush label={t('books.totalTax')} value={money(totalTax)} />
              {taxParts.map(([key, value]) => (
                <AmountRow key={key} sub label={t(key)} value={money(value)} />
              ))}
            </div>
          ) : null}
          {extras.map(([key, value, show, tone]) => (
            <AmountRow key={key} label={t(key)} value={show(value)} tone={tone} />
          ))}
        </dl>
      </div>

      <div className="card flex flex-col gap-3">
        <h3 className="text-sm font-semibold">{t('review.lines')}</h3>
        {b.lines && b.lines.length > 0 ? (
          <div className="-mx-1 overflow-x-auto">
            <table className="w-full text-left text-xs tabular-nums">
              <thead>
                <tr className="border-b border-ink-200 text-[11px] uppercase tracking-wide text-ink-600">
                  <th className="px-1 py-2 font-semibold">{t('line.name')}</th>
                  <th className="px-1 py-2 text-right font-semibold">{t('line.quantity')}</th>
                  <th className="px-1 py-2 text-right font-semibold">{t('line.rate')}</th>
                  <th className="px-1 py-2 text-right font-semibold">{t('line.gst_rate')}</th>
                  <th className="px-1 py-2 text-right font-semibold">{t('line.amount')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-100">
                {b.lines.map((line) => (
                  <tr key={line.id} className="align-top">
                    <td className="px-1 py-2.5 font-medium text-ink">{line.name || t('delivery.unnamedItem')}</td>
                    <td className="whitespace-nowrap px-1 py-2.5 text-right text-ink-800">
                      {formatNumber(line.quantity)}
                      {line.unit ? ` ${line.unit}` : ''}
                    </td>
                    <td className="whitespace-nowrap px-1 py-2.5 text-right text-ink-800">{money(line.rate)}</td>
                    <td className="whitespace-nowrap px-1 py-2.5 text-right text-ink-800">
                      {line.gst_rate === null || line.gst_rate === undefined ? '' : `${formatNumber(line.gst_rate)}%`}
                    </td>
                    <td className="whitespace-nowrap px-1 py-2.5 text-right text-sm font-bold text-ink">
                      {money(line.amount)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-xs text-ink-600">{t('review.noLines')}</p>
        )}
      </div>

      <div className="card flex flex-col gap-3">
        <h3 className="text-sm font-semibold">{t('review.billType')}</h3>
        <ul className="flex flex-col gap-2">
          {BILL_TYPES.map((type) => {
            const selected = b.bill_type === type;
            return (
              <li key={type}>
                <button
                  type="button"
                  aria-pressed={selected}
                  disabled={!editable || saveType.isPending}
                  onClick={() => (selected ? null : saveType.mutate(type))}
                  className={`flex w-full items-center justify-between rounded-2xl border-2 px-4 py-3 text-left text-sm font-medium transition active:scale-[0.99] disabled:cursor-default ${
                    selected ? 'border-leaf-400 bg-leaf-50 text-leaf-900' : 'border-ink-200 bg-white text-ink-800'
                  }`}
                >
                  {t(`billType.${type}`)}
                  {selected ? (
                    <span
                      aria-hidden="true"
                      className="flex h-6 w-6 items-center justify-center rounded-full bg-leaf-400 text-white"
                    >
                      <svg width="14" height="10" viewBox="0 0 14 10" fill="none">
                        <path
                          d="M1.5 5.5L4.5 8.5L12.5 1.5"
                          stroke="currentColor"
                          strokeWidth="2.5"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                        />
                      </svg>
                    </span>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
        {editable ? <p className="text-xs text-ink-600">{t('review.typeHint')}</p> : null}
      </div>

      {isOwner ? (
        <div className="card flex flex-col gap-2">
          <label htmlFor="bill-title" className="text-xs font-semibold text-ink-800">
            {t('scan.titleLabel')}
          </label>
          <div className="flex gap-2">
            <input
              id="bill-title"
              type="text"
              value={titleValue}
              maxLength={120}
              placeholder={t('scan.billNumber', { id: b.id })}
              onChange={(event) => setTitleEdit(event.target.value)}
              className="field min-w-0 flex-1"
              disabled={!editable}
            />
            {titleChanged ? (
              <button
                type="button"
                className="btn-secondary shrink-0"
                disabled={saveTitle.isPending}
                onClick={() => saveTitle.mutate(titleEdit.trim(), { onSuccess: () => setTitleEdit(null) })}
              >
                {saveTitle.isPending ? t('review.saving') : t('review.save')}
              </button>
            ) : null}
          </div>
          <p className="text-xs text-ink-600">{t('scan.titleHint')}</p>
        </div>
      ) : null}

      {actionError ? (
        <p role="alert" className="font-medium text-coral-600">
          {errorText(actionError)}
        </p>
      ) : null}

      {editable && b.duplicate_of && !actionError ? (
        <p role="alert" className="font-medium text-coral-600">
          {t('review.error.conflict', { id: b.duplicate_of })}
        </p>
      ) : null}

      {editable && confirming && !duplicate ? (
        <div className="card flex flex-col gap-3">
          <p className="text-sm font-semibold">{t('review.overrideTitle', { count: failed.length })}</p>
          <label className="flex flex-col gap-1 text-xs text-ink-700">
            {t('review.overrideReason')}
            <input
              className="field"
              value={reason}
              maxLength={500}
              onChange={(event) => setReason(event.target.value)}
              placeholder={t('review.overridePlaceholder')}
            />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <button type="button" className="btn-secondary" onClick={() => setConfirming(false)}>
              {t('review.cancel')}
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={approve.isPending || !reason.trim()}
              onClick={postAnyway}
            >
              {approve.isPending ? t('review.posting') : t('review.postAnyway')}
            </button>
          </div>
        </div>
      ) : editable ? (
        <div className="grid grid-cols-2 gap-3">
          <button type="button" className="btn-secondary" disabled={reject.isPending} onClick={() => reject.mutate()}>
            {reject.isPending ? t('review.rejecting') : t('review.reject')}
          </button>
          <button type="button" className="btn-primary" disabled={approve.isPending || Boolean(duplicate)} onClick={onPost}>
            {approve.isPending ? t('review.posting') : t('review.post')}
          </button>
        </div>
      ) : b.status !== 'needs_review' ? (
        <p className="text-center text-xs text-ink-600">{t('review.notEditable')}</p>
      ) : null}
    </section>
  );
}
