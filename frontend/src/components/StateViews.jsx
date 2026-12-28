import { useT } from '../i18n/index.jsx';

const ERROR_KEYS = {
  network: 'error.network',
  unauthorized: 'error.unauthorized',
  forbidden: 'error.forbidden',
  server: 'error.server',
};

// Maps any thrown error to a translated message. Raw server text is not shown,
// because it would not follow the selected language (Requirement 25.11).
export function errorMessageKey(error) {
  return ERROR_KEYS[error?.kind] ?? 'error.generic';
}

export function LoadingState({ message }) {
  const t = useT();
  return (
    <div role="status" aria-live="polite" className="flex animate-fade-in flex-col items-center gap-3 px-4 py-12 text-ink-700">
      <span
        aria-hidden="true"
        className="h-9 w-9 animate-spin rounded-full border-4 border-leaf-100 border-t-leaf-500"
      />
      <p className="text-xs font-medium">{message ?? t('state.loading')}</p>
    </div>
  );
}

export function EmptyState({ title, message, action }) {
  const t = useT();
  return (
    <div className="flex animate-rise flex-col items-center gap-2 rounded-3xl bg-cream px-6 py-12 text-center">
      <span aria-hidden="true" className="mb-2 flex h-14 w-14 items-center justify-center rounded-2xl bg-white shadow-card">
        <span className="h-5 w-5 rotate-45 rounded-md bg-leaf-400" />
      </span>
      <p className="text-base font-bold">{title ?? t('state.emptyTitle')}</p>
      {message ? <p className="max-w-sm text-ink-700">{message}</p> : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}

export function ErrorState({ error, onRetry }) {
  const t = useT();
  return (
    <div role="alert" className="flex animate-rise flex-col items-center gap-3 rounded-3xl bg-coral-100 px-6 py-10 text-center">
      <p className="text-base font-bold text-coral-600">{t('state.errorTitle')}</p>
      <p className="max-w-sm text-ink-800">{t(errorMessageKey(error))}</p>
      {onRetry ? (
        <button type="button" className="btn-primary" onClick={onRetry}>
          {t('state.retry')}
        </button>
      ) : null}
    </div>
  );
}
