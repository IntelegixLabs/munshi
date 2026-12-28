import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client.js';
import SourceTag from '../components/SourceTag.jsx';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import { billTitle } from '../lib/billTitle.js';
import { rupees } from '../lib/rupees.js';

export default function NeedsLook() {
  const t = useT();
  const bills = useQuery({
    queryKey: ['bills', 'needs_review'],
    queryFn: () => api('/bills?status=needs_review&limit=200'),
  });

  return (
    <section className="flex flex-col gap-4">
      {bills.isPending ? (
        <LoadingState />
      ) : bills.isError ? (
        <ErrorState error={bills.error} onRetry={() => bills.refetch()} />
      ) : bills.data.length === 0 ? (
        <EmptyState title={t('needs.emptyTitle')} message={t('needs.emptyMessage')} />
      ) : (
        <ul className="flex flex-col gap-3">
          {bills.data.map((bill) => (
            <li key={bill.id}>
              <Link
                to={`/needs-a-look/${bill.id}`}
                className="flex items-end justify-between gap-3 card"
              >
                <span className="flex min-w-0 flex-col gap-1">
                  <span className="break-words text-base font-semibold">{billTitle(bill, t)}</span>
                  <span>
                    <SourceTag source={bill.source} />
                  </span>
                  <span className="font-medium text-gold-600">
                    {t('scan.needsReviewHint', { count: bill.failed_check_count })}
                  </span>
                </span>
                {rupees(bill.total) ? (
                  <span className="shrink-0 text-xl font-bold tabular-nums tracking-tight">{rupees(bill.total)}</span>
                ) : null}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
