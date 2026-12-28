import { useT } from '../i18n/index.jsx';

const STYLES = {
  processing: 'bg-ocean-100 text-ocean-600',
  needs_review: 'bg-gold-100 text-gold-600',
  posted: 'bg-leaf-100 text-leaf-800',
  rejected: 'bg-coral-100 text-coral-600',
  failed: 'bg-coral-600 text-white',
};

export default function StatusBadge({ status }) {
  const t = useT();
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${STYLES[status] ?? 'bg-ink-100 text-ink-800'}`}
    >
      {status === 'processing' ? (
        <span
          aria-hidden="true"
          className="h-3 w-3 animate-spin rounded-full border-2 border-ocean-500/30 border-t-ocean-500"
        />
      ) : null}
      {t(`bill.status.${status}`)}
    </span>
  );
}
