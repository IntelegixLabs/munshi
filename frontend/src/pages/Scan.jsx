import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link, useNavigate } from 'react-router-dom';
import { Camera, CameraOff, Receipt, Upload, X } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import StatusBadge from '../components/StatusBadge.jsx';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews.jsx';
import { isUnusable, PreviewStep, ReadingStep, ResultStep } from '../components/CapturedBill.jsx';
import { useT } from '../i18n/index.jsx';
import { billTitle } from '../lib/billTitle.js';
import { rupees } from '../lib/rupees.js';

export const POLL_MS = 2000;
const UPLOAD_ERROR_KEYS = {
  unsupported_type: 'scan.error.unsupported_type',
  extension_mismatch: 'scan.error.unsupported_type',
  too_large: 'scan.error.too_large',
  duplicate_file: 'scan.error.duplicate_file',
};

// Polls every 2 seconds while any bill is still processing (Requirement 7.11).
export function billsQueryOptions() {
  return {
    queryKey: ['bills', 'recent'],
    queryFn: () => api('/bills?limit=20'),
    refetchInterval: (query) =>
      query.state.data?.some((bill) => bill.status === 'processing') ? POLL_MS : false,
  };
}

function formatTotal(total) {
  if (total === null || total === undefined) return null;
  return rupees(total) || null;
}

function BillRow({ bill, isOwner }) {
  const t = useT();
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['bills'] });
  const retry = useMutation({
    mutationFn: () => api(`/bills/${bill.id}/reread`, { method: 'POST' }),
    onSuccess: refresh,
  });
  const reject = useMutation({
    mutationFn: () => api(`/bills/${bill.id}/reject`, { method: 'POST', body: {} }),
    onSuccess: refresh,
  });
  const title = billTitle(bill, t);
  const total = formatTotal(bill.total);

  return (
    <li className="flex flex-col gap-2 card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 break-words text-base font-semibold">{title}</span>
        <StatusBadge status={bill.status} />
      </div>
      <div className="flex items-end justify-between gap-3">
        <span className="text-sm text-gray-700">{bill.bill_type ? t(`billType.${bill.bill_type}`) : ''}</span>
        {total ? <span className="text-xl font-bold tabular-nums tracking-tight">{total}</span> : null}
      </div>
      {bill.status === 'processing' ? (
        <p role="status" className="text-gray-700">
          {t('scan.processingHint')}
        </p>
      ) : null}
      {bill.status === 'failed' ? (
        <p className="font-medium text-coral-600">{t('scan.failedHint')}</p>
      ) : null}
      {bill.status === 'needs_review' ? (
        <p className="font-medium text-gold-600">{t('scan.needsReviewHint', { count: bill.failed_check_count })}</p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {bill.status === 'needs_review' ? (
          <Link to={`/needs-a-look/${bill.id}`} className="btn-secondary">
            {t('scan.review')}
          </Link>
        ) : null}
        {bill.status === 'rejected' ? (
          <Link to={`/needs-a-look/${bill.id}`} className="btn-secondary">
            {t('scan.viewBill')}
          </Link>
        ) : null}
        {bill.status === 'posted' && isOwner ? (
          <Link to={`/scan/${bill.id}/delivery`} className="btn-secondary">
            {t('delivery.check')}
          </Link>
        ) : null}
        {bill.status === 'failed' && isOwner ? (
          <>
            <button type="button" className="btn-primary" disabled={retry.isPending} onClick={() => retry.mutate()}>
              {t('scan.retry')}
            </button>
            <button type="button" className="btn-secondary" disabled={reject.isPending} onClick={() => reject.mutate()}>
              {t('review.reject')}
            </button>
          </>
        ) : null}
      </div>
      {retry.isError || reject.isError ? (
        <p role="alert" className="font-medium text-coral-600">
          {t('error.generic')}
        </p>
      ) : null}
    </li>
  );
}

// Opens the rear camera as soon as the page loads. status is 'starting', 'on' or 'denied'.
// 'denied' covers every case where no picture can be taken: the person said no, closed the
// prompt, has no camera, or the browser does not allow camera access on this address.
function useCamera(enabled) {
  const videoRef = useRef(null);
  const [status, setStatus] = useState(() => (navigator.mediaDevices?.getUserMedia ? 'starting' : 'denied'));

  useEffect(() => {
    if (!enabled || !navigator.mediaDevices?.getUserMedia) return undefined;
    let cancelled = false;
    let stream = null;
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: { ideal: 'environment' } }, audio: false })
      .then((opened) => {
        if (cancelled) {
          opened.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = opened;
        if (videoRef.current) videoRef.current.srcObject = opened;
        setStatus('on');
      })
      .catch(() => {
        if (!cancelled) setStatus('denied');
      });
    return () => {
      cancelled = true;
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, [enabled]);

  return { videoRef, status };
}

export default function Scan() {
  const t = useT();
  const navigate = useNavigate();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const queryClient = useQueryClient();
  const filesRef = useRef(null);
  const [fileErrors, setFileErrors] = useState([]);
  const [showRecent, setShowRecent] = useState(false);
  const { videoRef, status: cameraStatus } = useCamera(isOwner);
  const cameraOpen = isOwner && cameraStatus !== 'denied';

  const bills = useQuery({ ...billsQueryOptions(), enabled: showRecent || !isOwner });

  const upload = useMutation({
    // source tells the server how the bill came in: 'camera' (a photo taken here) or 'upload'.
    mutationFn: async ({ files, source }) => {
      const form = new FormData();
      form.append('source', source);
      files.forEach((file) => form.append('files', file));
      return api('/bills', { method: 'POST', body: form });
    },
    onSuccess: (data) => setFileErrors(data?.errors ?? []),
    onError: (error) => setFileErrors(error?.detail?.errors ?? []),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['bills'] }),
  });

  // Files chosen from the device go straight to the server; the recent bills then open.
  const onPick = (event) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';
    if (files.length === 0) return;
    setFileErrors([]);
    upload.mutate({ files, source: 'upload' }, { onSettled: () => setShowRecent(true) });
  };

  // A photo taken with the camera is held back until the person accepts it.
  // captured: { file, url } while a photo is being previewed, read or shown.
  const [captured, setCaptured] = useState(null);
  const [sending, setSending] = useState(false);
  const [billId, setBillId] = useState(null);

  useEffect(() => {
    const url = captured?.url;
    return () => {
      if (url) URL.revokeObjectURL(url);
    };
  }, [captured]);

  // The bill is read in the background, so ask for it every 2 seconds until it is done.
  const readBill = useQuery({
    queryKey: ['bill', billId],
    queryFn: () => api(`/bills/${billId}`),
    enabled: billId !== null,
    refetchInterval: (query) => (query.state.data?.status === 'processing' ? POLL_MS : false),
  });

  // The title the person typed. null until they type, so the detected name shows first.
  const [titleEdit, setTitleEdit] = useState(null);

  // Back to the live camera. Nothing is sent or deleted here.
  const discardPhoto = () => {
    setCaptured(null);
    setSending(false);
    setBillId(null);
    setTitleEdit(null);
    setFileErrors([]);
    upload.reset();
  };

  const sendPhoto = () => {
    setFileErrors([]);
    setSending(true);
    upload.mutate({ files: [captured.file], source: 'camera' }, {
      onSuccess: (data) => {
        const first = data?.bills?.[0];
        if (first) setBillId(first.id);
        else setSending(false); // nothing was accepted; the reasons are in fileErrors
      },
      onError: () => setSending(false),
    });
  };

  const readDone =
    billId !== null && (readBill.isError || (readBill.data && readBill.data.status !== 'processing'));
  let photoStep = null;
  if (captured) photoStep = !sending ? 'preview' : readDone ? 'result' : 'reading';

  // A bill that could not be read is not kept unless the person says so ("Save anyway").
  // The server already holds it while it is read, so it is deleted again on Retake, and when the
  // person leaves this page without choosing.
  const unusable = photoStep === 'result' && isUnusable(readBill.data);
  const titleValue = titleEdit ?? readBill.data?.title ?? readBill.data?.supplier_name ?? '';
  const unsavedRef = useRef(null);
  useEffect(() => {
    unsavedRef.current = unusable ? billId : null;
  });
  useEffect(
    () => () => {
      const id = unsavedRef.current;
      if (id !== null) api(`/bills/${id}`, { method: 'DELETE' }).catch(() => {});
    },
    [],
  );

  const saveTitle = useMutation({
    mutationFn: ({ id, value }) => api(`/bills/${id}/title`, { method: 'PATCH', body: { title: value } }),
  });
  const dropBill = useMutation({ mutationFn: (id) => api(`/bills/${id}`, { method: 'DELETE' }) });

  const afterDecision = () => {
    queryClient.invalidateQueries({ queryKey: ['bills'] });
    discardPhoto();
  };

  // Continue (a good bill) and Save anyway (an unreadable one): keep the bill, with its title.
  const keepBill = () => {
    const data = readBill.data;
    unsavedRef.current = null;
    const wanted = titleValue.trim();
    if (!data || wanted === (data.title ?? '')) {
      afterDecision();
      return;
    }
    saveTitle.mutate({ id: data.id, value: wanted || null }, { onSuccess: afterDecision });
  };

  // Retake: remove the bill that was just made from the server, then back to the camera.
  // The server only deletes failed and needs-review bills. A bill that was already posted stays.
  const dropAndRetake = () => {
    const data = readBill.data;
    if (!data || !['failed', 'needs_review'].includes(data.status)) {
      unsavedRef.current = null;
      afterDecision();
      return;
    }
    dropBill.mutate(data.id, {
      onSuccess: () => {
        unsavedRef.current = null;
        afterDecision();
      },
    });
  };

  // Saves the current camera frame as a JPEG and shows it for a decision.
  const takePhoto = () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth) return;
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d').drawImage(video, 0, 0);
    canvas.toBlob(
      (blob) => {
        if (!blob) return;
        setFileErrors([]);
        setCaptured({
          file: new File([blob], `bill-${Date.now()}.jpg`, { type: 'image/jpeg' }),
          url: URL.createObjectURL(blob),
        });
      },
      'image/jpeg',
      0.92,
    );
  };

  const showGenericUploadError = upload.isError && fileErrors.length === 0;

  // Plain text for the preview screen when the server turned the photo down.
  const uploadErrorText = showGenericUploadError
    ? t('scan.error.upload')
    : fileErrors.length > 0
      ? fileErrors.map((item) => t(UPLOAD_ERROR_KEYS[item.code] ?? 'scan.error.upload')).join(' ')
      : null;

  const filesInput = (
    <input
      ref={filesRef}
      type="file"
      accept="image/jpeg,image/png,application/pdf,.jpg,.jpeg,.png,.pdf"
      multiple
      className="hidden"
      data-testid="files-input"
      aria-label={t('scan.chooseFiles')}
      onChange={onPick}
    />
  );

  const uploadMessages = (
    <>
      {upload.isPending ? <LoadingState message={t('scan.uploading')} /> : null}
      {showGenericUploadError ? (
        <p role="alert" className="font-medium text-coral-600">
          {t('scan.error.upload')}
        </p>
      ) : null}
      {fileErrors.length > 0 ? (
        <ul role="alert" className="flex flex-col gap-1 font-medium text-coral-600">
          {fileErrors.map((item, index) => (
            <li key={`${item.filename}-${index}`}>
              {item.filename}: {t(UPLOAD_ERROR_KEYS[item.code] ?? 'scan.error.upload')}
            </li>
          ))}
        </ul>
      ) : null}
    </>
  );

  const recentList = bills.isPending ? (
    <LoadingState />
  ) : bills.isError ? (
    <ErrorState error={bills.error} onRetry={() => bills.refetch()} />
  ) : bills.data.length === 0 ? (
    <EmptyState title={t('scan.emptyTitle')} message={t('scan.emptyMessage')} />
  ) : (
    <ul className="flex flex-col gap-3">
      {bills.data.map((bill) => (
        <BillRow key={bill.id} bill={bill} isOwner={isOwner} />
      ))}
    </ul>
  );

  // Full-screen camera (as wide as the app column). It covers the header and the bottom bar.
  // It is rendered into document.body: a position:fixed element inside the animated page wrapper
  // would be sized against that wrapper instead of the screen.
  if (cameraOpen) {
    return createPortal(
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t('nav.scan')}
        className="fixed inset-y-0 left-1/2 z-50 w-full max-w-md -translate-x-1/2 overflow-hidden bg-black text-white"
      >
        <video
          ref={videoRef}
          autoPlay
          playsInline
          muted
          aria-label={t('scan.camera')}
          className="h-full w-full object-contain"
        />
        {cameraStatus === 'starting' ? (
          <p role="status" className="absolute inset-0 flex items-center justify-center">
            {t('scan.cameraStarting')}
          </p>
        ) : null}

        <button
          type="button"
          onClick={() => navigate('/')}
          className="absolute right-4 top-[calc(1rem+env(safe-area-inset-top))] inline-flex min-h-10 items-center gap-1 rounded-full bg-black/60 px-3 font-medium"
        >
          <X size={20} aria-hidden="true" />
          {t('scan.closeCamera')}
        </button>

        {!captured && (upload.isPending || showGenericUploadError || fileErrors.length > 0) ? (
          <div className="absolute inset-x-4 top-[calc(4.5rem+env(safe-area-inset-top))] rounded-2xl bg-white p-3 text-ink shadow-float animate-sheet">
            {uploadMessages}
          </div>
        ) : null}

        <div className="absolute bottom-[calc(1.5rem+env(safe-area-inset-bottom))] left-1/2 z-20 flex w-[calc(100%-2rem)] max-w-[20rem] -translate-x-1/2 items-center justify-between">
          {/* Recent bills */}
          <button
            type="button"
            aria-label={t('scan.recent')}
            aria-expanded={showRecent}
            onClick={() => setShowRecent((open) => !open)}
            className="flex h-14 w-14 items-center justify-center rounded-full border border-white/15 bg-ink-900/80 text-white backdrop-blur-md transition active:scale-90"
          >
            <Receipt size={22} strokeWidth={1.8} aria-hidden="true" />
          </button>

          {/* Shutter — outer ring + inner disc with camera icon */}
          <button
            type="button"
            aria-label={t('scan.camera')}
            disabled={cameraStatus !== 'on' || upload.isPending}
            onClick={takePhoto}
            className="group relative flex h-20 w-20 items-center justify-center rounded-full transition duration-150 active:scale-90 disabled:opacity-40"
          >
            {/* Outer ring */}
            <span
              aria-hidden="true"
              className={`absolute inset-0 rounded-full border-[3px] border-white/70 ${cameraStatus === 'on' && !upload.isPending ? 'animate-pulse-ring' : ''}`}
            />
            {/* Inner disc */}
            <span
              aria-hidden="true"
              className="absolute inset-[6px] rounded-full bg-gradient-to-br from-white via-white to-gray-200 shadow-lg transition duration-150 group-active:scale-90 group-active:from-gray-100 group-active:to-gray-300"
            />
            {/* Icon */}
            <Camera size={22} strokeWidth={1.8} className="relative z-10 text-gray-700" aria-hidden="true" />
          </button>

          {/* Upload */}
          <button
            type="button"
            aria-label={t('scan.uploadFromDevice')}
            disabled={upload.isPending}
            onClick={() => filesRef.current?.click()}
            className="flex h-14 w-14 items-center justify-center rounded-full border border-white/15 bg-ink-900/80 text-white backdrop-blur-md transition active:scale-90 disabled:opacity-50"
          >
            <Upload size={22} strokeWidth={1.8} aria-hidden="true" />
          </button>
        </div>

        {photoStep === 'preview' ? (
          <PreviewStep
            url={captured.url}
            errors={uploadErrorText}
            onReject={discardPhoto}
            onContinue={sendPhoto}
          />
        ) : null}
        {photoStep === 'reading' ? <ReadingStep url={captured.url} uploading={upload.isPending} /> : null}
        {photoStep === 'result' ? (
          <ResultStep
            url={captured.url}
            bill={readBill}
            title={titleValue}
            onTitleChange={setTitleEdit}
            busy={saveTitle.isPending || dropBill.isPending}
            saveFailed={saveTitle.isError || dropBill.isError}
            onContinue={keepBill}
            onSaveAnyway={keepBill}
            onRetake={dropAndRetake}
          />
        ) : null}

        {showRecent && !captured ? (
          <div className="absolute inset-x-0 bottom-0 z-30 flex max-h-[75%] flex-col gap-3 overflow-y-auto rounded-t-3xl bg-white p-5 text-ink shadow-float animate-sheet">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">{t('scan.recent')}</h2>
              <button
                type="button"
                aria-label={t('scan.hideRecent')}
                onClick={() => setShowRecent(false)}
                className="flex h-10 w-10 items-center justify-center rounded-full"
              >
                <X size={22} aria-hidden="true" />
              </button>
            </div>
            {recentList}
          </div>
        ) : null}
        {filesInput}
      </div>,
      document.body,
    );
  }

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('nav.scan')}</h1>

      {isOwner ? (
        <div className="flex flex-col gap-3">
          <div className="flex flex-col items-center gap-3 rounded-3xl bg-cream p-8 text-center">
            <CameraOff size={48} strokeWidth={1.6} aria-hidden="true" />
            <p className="text-base font-semibold">{t('scan.cameraDenied')}</p>
          </div>
          <button
            type="button"
            className="btn-primary w-full gap-2"
            disabled={upload.isPending}
            onClick={() => filesRef.current?.click()}
          >
            <Upload size={20} aria-hidden="true" />
            {t('scan.uploadFromDevice')}
          </button>
          {filesInput}
          {uploadMessages}
          <button
            type="button"
            className="btn-secondary w-full"
            aria-expanded={showRecent}
            onClick={() => setShowRecent((open) => !open)}
          >
            {t('scan.recent')}
          </button>
        </div>
      ) : (
        <p className="text-gray-700">{t('scan.readOnly')}</p>
      )}

      {showRecent || !isOwner ? recentList : null}
    </section>
  );
}
