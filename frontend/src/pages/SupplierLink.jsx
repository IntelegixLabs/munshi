import { useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { APP_NAME } from '../config.js';
import { LoadingState } from '../components/StateViews.jsx';
import { useI18n } from '../i18n/index.jsx';
import { LANGUAGES } from '../lib/session.js';
import { qty, rupees } from '../lib/rupees.js';

const MAX_REPLY = 1000;

// The supplier's page. It needs no login: the token in the address is the only key, so every call
// is sent without the shop's session. Texts are rendered by React, which escapes them.
function actionErrorKey(error) {
  if (error?.status === 413) return 'supplier.fileTooBig';
  if (error?.status === 415) return 'supplier.fileType';
  if (error?.status === 409) return 'supplier.closedNow';
  if (error?.status === 404) return 'supplier.notFound';
  if (error?.kind === 'network') return 'error.network';
  return 'supplier.invalid';
}

export default function SupplierLink() {
  const { token } = useParams();
  const { t, language, setLanguage } = useI18n();
  const queryClient = useQueryClient();
  const fileRef = useRef(null);
  const [reply, setReply] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [sent, setSent] = useState(false);
  const path = `/public/disputes/${encodeURIComponent(token ?? '')}`;

  const view = useQuery({
    queryKey: ['public-dispute', token],
    queryFn: () => api(path, { auth: false }),
    retry: false,
  });
  const send = useMutation({
    mutationFn: ({ action, text, file }) => {
      const form = new FormData();
      form.append('action', action);
      if (text) form.append('text', text);
      if (file) form.append('file', file);
      return api(path, { method: 'POST', body: form, auth: false });
    },
    onSuccess: (data) => {
      queryClient.setQueryData(['public-dispute', token], data);
      setReply('');
      setConfirming(false);
      setSent(true);
    },
  });

  const onPick = (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (file) send.mutate({ action: 'credit_note', file });
  };

  const d = view.data;
  const note = d ? (language === 'hi' ? d.debit_note_hi : d.debit_note_en) : '';
  const replyText = reply.trim();

  let body;
  if (view.isPending) {
    body = <LoadingState message={t('supplier.loading')} />;
  } else if (view.isError) {
    body = (
      <div role="alert" className="flex flex-col items-center gap-2 px-4 py-12 text-center">
        <p className="text-base font-semibold text-black">
          {t(view.error?.status === 404 ? 'supplier.notFound' : 'error.network')}
        </p>
        {view.error?.status === 404 ? null : (
          <button type="button" className="btn-primary" onClick={() => view.refetch()}>
            {t('state.retry')}
          </button>
        )}
      </div>
    );
  } else {
    body = (
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-lg font-semibold">
            {d.supplier_name || t('disputes.unknownSupplier')}
            {d.bill_number ? ` · ${d.bill_number}` : ''}
          </h1>
          <span className="rounded-full bg-ink-100 px-2.5 py-0.5 text-xs font-semibold">{t(`dispute.status.${d.status}`)}</span>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-gray-800">
          <span>{t(`dispute.kind.${d.kind}`)}</span>
          <span className="font-semibold">{rupees(d.amount)}</span>
        </div>
        {d.items.length > 0 ? (
          <div>
            <p className="font-semibold">{t('supplier.items')}</p>
            <ul className="list-disc pl-5">
              {d.items.map((item, index) => (
                <li key={index}>
                  {item.name}: {qty(item.quantity)} {item.unit}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <div>
          <p className="font-semibold">{t('disputes.debitNote')}</p>
          <pre className="mt-1 whitespace-pre-wrap card font-sans">{note}</pre>
        </div>

        {d.replies.length > 0 ? (
          <div>
            <p className="font-semibold">{t('supplier.yourReplies')}</p>
            <ul className="mt-1 flex flex-col gap-1">
              {d.replies.map((r, index) => (
                <li key={index} className="card !p-3">
                  <span className="font-semibold">{t(`supplier.action.${r.action}`)}</span>
                  {r.text ? <span className="whitespace-pre-wrap">{`: ${r.text}`}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {d.can_respond ? (
          <div className="flex flex-col gap-3 card">
            {confirming ? (
              <div className="flex flex-wrap items-center gap-2">
                <span>{t('supplier.acceptAsk', { amount: rupees(d.amount) })}</span>
                <button type="button" className="btn-primary" disabled={send.isPending} onClick={() => send.mutate({ action: 'accept' })}>
                  {t('supplier.acceptYes')}
                </button>
                <button type="button" className="btn-secondary" onClick={() => setConfirming(false)}>
                  {t('supplier.cancel')}
                </button>
              </div>
            ) : (
              <button type="button" className="btn-primary self-start" onClick={() => setConfirming(true)}>
                {t('supplier.accept')}
              </button>
            )}

            <label className="flex flex-col gap-1">
              <span className="text-gray-700">{t('supplier.replyLabel')}</span>
              <textarea
                className="field min-h-24"
                maxLength={MAX_REPLY}
                value={reply}
                onChange={(event) => setReply(event.target.value)}
              />
            </label>
            <button
              type="button"
              className="btn-secondary self-start"
              disabled={!replyText || send.isPending}
              onClick={() => send.mutate({ action: 'reply', text: replyText })}
            >
              {t('supplier.sendReply')}
            </button>

            <div>
              <button type="button" className="btn-secondary" disabled={send.isPending} onClick={() => fileRef.current?.click()}>
                {t('supplier.attach')}
              </button>
              <input
                ref={fileRef}
                type="file"
                accept="image/jpeg,image/png,application/pdf,.jpg,.jpeg,.png,.pdf"
                className="hidden"
                aria-label={t('supplier.attach')}
                onChange={onPick}
              />
              <p className="mt-1 text-xs text-gray-600">{t('supplier.fileHint')}</p>
            </div>
            {send.isError ? (
              <p role="alert" className="font-medium text-coral-600">
                {t(actionErrorKey(send.error))}
              </p>
            ) : null}
            {sent && !send.isError ? <p role="status">{t('supplier.thanks')}</p> : null}
          </div>
        ) : (
          <p role="status" className="font-semibold">
            {t('supplier.closed')}
          </p>
        )}
        <p className="text-xs text-gray-600">{t('supplier.expires', { date: String(d.expires_at).slice(0, 10) })}</p>
      </div>
    );
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-md flex-col gap-4 bg-white p-4 text-black">
      <div className="flex items-center justify-between gap-2">
        <span className="text-base font-bold">{APP_NAME}</span>
        <div role="group" aria-label={t('lang.switchLabel')} className="inline-flex overflow-hidden rounded-2xl border border-ink-200">
          {LANGUAGES.map((code) => (
            <button
              key={code}
              type="button"
              aria-pressed={code === language}
              onClick={() => setLanguage(code)}
              className={`min-h-10 px-3 text-xs font-medium ${code === language ? 'bg-leaf-400 text-ink' : 'bg-white text-ink-700'}`}
            >
              {t(`lang.${code}`)}
            </button>
          ))}
        </div>
      </div>
      {body}
    </main>
  );
}
