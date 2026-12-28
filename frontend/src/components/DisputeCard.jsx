import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { API_BASE, api } from '../api/client.js';
import { errorMessageKey } from './StateViews.jsx';
import { useI18n } from '../i18n/index.jsx';
import { qty, rupees } from '../lib/rupees.js';

// photo_urls are full paths such as /api/v1/disputes/1/photos/0; the client adds the base.
const toApiPath = (url) => (url.startsWith(API_BASE) ? url.slice(API_BASE.length) : url);

function Photo({ url, alt }) {
  const photo = useQuery({
    queryKey: ['dispute-photo', url],
    queryFn: () => api(toApiPath(url), { blob: true }),
    staleTime: Infinity,
  });
  const [src, setSrc] = useState(null);
  useEffect(() => {
    if (!photo.data) return undefined;
    const objectUrl = URL.createObjectURL(photo.data);
    setSrc(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [photo.data]);
  if (!src) return <span className="h-20 w-20 rounded-2xl bg-canvas" aria-hidden="true" />;
  return <img src={src} alt={alt} className="h-20 w-20 rounded-2xl border border-gray-200 object-cover" />;
}

// One dispute: amount, debit note in the selected language, WhatsApp share, photos and status.
// The user presses send in WhatsApp; nothing is sent from here (Requirement 13.9).
export default function DisputeCard({ dispute, isOwner }) {
  const { t, language } = useI18n();
  const queryClient = useQueryClient();
  const fileRef = useRef(null);
  const [settled, setSettled] = useState('');
  const [resolving, setResolving] = useState(false);

  const refresh = (data) => {
    queryClient.invalidateQueries({ queryKey: ['disputes'] });
    return data;
  };
  const patch = useMutation({
    mutationFn: (body) => api(`/disputes/${dispute.id}`, { method: 'PATCH', body }),
    onSuccess: () => {
      setResolving(false);
      refresh();
    },
  });
  const upload = useMutation({
    mutationFn: (file) => {
      const form = new FormData();
      form.append('file', file);
      return api(`/disputes/${dispute.id}/photos`, { method: 'POST', body: form });
    },
    onSuccess: refresh,
  });

  const onPick = (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (file) upload.mutate(file);
  };

  const linkQuery = useQuery({
    queryKey: ['dispute-link', dispute.id],
    queryFn: () => api(`/disputes/${dispute.id}/link`),
  });
  const [freshUrl, setFreshUrl] = useState(null);
  const [copied, setCopied] = useState(false);
  const createLink = useMutation({
    mutationFn: () => api(`/disputes/${dispute.id}/link`, { method: 'POST' }),
    onSuccess: (data) => {
      setFreshUrl(data.url);
      setCopied(false);
      queryClient.invalidateQueries({ queryKey: ['dispute-link', dispute.id] });
    },
  });
  const revokeLink = useMutation({
    mutationFn: () => api(`/disputes/${dispute.id}/link`, { method: 'DELETE' }),
    onSuccess: () => {
      setFreshUrl(null);
      queryClient.invalidateQueries({ queryKey: ['dispute-link', dispute.id] });
    },
  });
  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(freshUrl);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };
  const openCreditNote = async (url) => {
    const blob = await api(toApiPath(url), { blob: true });
    window.open(URL.createObjectURL(blob), '_blank', 'noopener');
  };
  const link = linkQuery.data;

  const note = language === 'hi' ? dispute.debit_note_hi : dispute.debit_note_en;
  const error = patch.error ?? upload.error ?? createLink.error ?? revokeLink.error;
  const closed = dispute.status === 'resolved' || dispute.status === 'rejected';
  const settledValue = settled.trim().replace(/,/g, '');
  const settledValid = /^\d+(\.\d{1,2})?$/.test(settledValue);

  return (
    <li className="flex flex-col gap-3 card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-base font-semibold">
          {dispute.supplier_name || t('disputes.unknownSupplier')}
          {dispute.bill_number ? ` · ${dispute.bill_number}` : ''}
        </span>
        <span className="rounded-full bg-ink-100 px-2.5 py-0.5 text-xs font-semibold">{t(`dispute.status.${dispute.status}`)}</span>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-gray-800">
        <span>{t(`dispute.kind.${dispute.kind}`)}</span>
        <span className="font-semibold">{rupees(dispute.amount)}</span>
        {dispute.settled_amount !== null && dispute.settled_amount !== undefined ? (
          <span>{t('disputes.settled', { amount: rupees(dispute.settled_amount) })}</span>
        ) : null}
      </div>
      {dispute.items.length > 0 ? (
        <ul className="list-disc pl-5">
          {dispute.items.map((item, index) => (
            <li key={index}>
              {item.name}: {qty(item.quantity)} {item.unit}
            </li>
          ))}
        </ul>
      ) : null}

      <div>
        <p className="font-semibold">{t('disputes.debitNote')}</p>
        <pre className="mt-1 whitespace-pre-wrap card font-sans">{note}</pre>
      </div>

      {dispute.whatsapp_url ? (
        <a href={dispute.whatsapp_url} target="_blank" rel="noopener noreferrer" className="btn-primary self-start">
          {t('disputes.whatsapp')}
        </a>
      ) : (
        <p className="text-gray-700">{t('disputes.noPhone')}</p>
      )}
      <p className="text-gray-700">{t('disputes.sendHint')}</p>

      {dispute.photo_urls.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {dispute.photo_urls.map((url, index) => (
            <Photo key={url} url={url} alt={t('disputes.photoAlt', { n: index + 1 })} />
          ))}
        </div>
      ) : null}

      {isOwner ? (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-secondary" disabled={upload.isPending} onClick={() => fileRef.current?.click()}>
              {upload.isPending ? t('disputes.uploading') : t('disputes.addPhoto')}
            </button>
            <input
              ref={fileRef}
              type="file"
              accept="image/jpeg,image/png,.jpg,.jpeg,.png"
              capture="environment"
              className="hidden"
              data-testid="dispute-photo-input"
              aria-label={t('disputes.addPhoto')}
              onChange={onPick}
            />
            {!closed ? (
              <>
                {dispute.status === 'open' ? (
                  <button type="button" className="btn-secondary" disabled={patch.isPending} onClick={() => patch.mutate({ status: 'sent' })}>
                    {t('disputes.markSent')}
                  </button>
                ) : null}
                <button type="button" className="btn-secondary" onClick={() => setResolving((value) => !value)}>
                  {t('disputes.resolve')}
                </button>
                <button type="button" className="btn-secondary" disabled={patch.isPending} onClick={() => patch.mutate({ status: 'rejected' })}>
                  {t('disputes.reject')}
                </button>
              </>
            ) : null}
          </div>
          {resolving && !closed ? (
            <div className="flex flex-wrap items-end gap-2">
              <label className="flex flex-col gap-1">
                <span className="text-gray-700">{t('disputes.settledAmount')}</span>
                <input className="field" inputMode="decimal" value={settled} onChange={(event) => setSettled(event.target.value)} />
              </label>
              <button
                type="button"
                className="btn-primary"
                disabled={!settledValid || patch.isPending}
                onClick={() => patch.mutate({ status: 'resolved', settled_amount: settledValue })}
              >
                {t('disputes.confirmResolve')}
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
      {link?.active || (isOwner && !closed) ? (
        <div className="flex flex-col gap-2 card">
          {link?.active ? (
            <p>{t('disputes.link.active', { date: String(link.expires_at).slice(0, 10) })}</p>
          ) : null}
          {freshUrl ? (
            <div className="flex flex-col gap-1">
              <p className="text-gray-700">{t('disputes.link.once')}</p>
              <input className="field" readOnly value={freshUrl} aria-label={t('disputes.link.copy')} onFocus={(event) => event.target.select()} />
            </div>
          ) : null}
          {isOwner ? (
            <div className="flex flex-wrap gap-2">
              {!closed ? (
                <button type="button" className="btn-secondary" disabled={createLink.isPending} onClick={() => createLink.mutate()}>
                  {t('disputes.link.create')}
                </button>
              ) : null}
              {freshUrl ? (
                <button type="button" className="btn-secondary" onClick={copyLink}>
                  {copied ? t('disputes.link.copied') : t('disputes.link.copy')}
                </button>
              ) : null}
              {link?.active ? (
                <button type="button" className="btn-secondary" disabled={revokeLink.isPending} onClick={() => revokeLink.mutate()}>
                  {t('disputes.link.revoke')}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
      {link?.responses?.length > 0 ? (
        <div>
          <p className="font-semibold">{t('disputes.link.responses')}</p>
          <ul className="mt-1 flex flex-col gap-1">
            {link.responses.map((r, index) => (
              <li key={index} className="card !p-3">
                <span className="font-semibold">{t(`disputes.link.action.${r.action}`)}</span>
                {r.text ? <span className="whitespace-pre-wrap">{`: ${r.text}`}</span> : null}
                {r.credit_note_url ? (
                  <button type="button" className="btn-secondary ml-2" onClick={() => openCreditNote(r.credit_note_url)}>
                    {t('disputes.link.viewCreditNote')}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {error ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(errorMessageKey(error))}
        </p>
      ) : null}
    </li>
  );
}
