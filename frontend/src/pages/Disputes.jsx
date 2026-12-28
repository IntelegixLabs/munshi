import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import DisputeCard from '../components/DisputeCard.jsx';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';

export default function Disputes() {
  const t = useT();
  const { me } = useAuth();
  const isOwner = me.data?.role === 'owner';
  const disputes = useQuery({ queryKey: ['disputes'], queryFn: () => api('/disputes') });

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('more.disputes')}</h1>
      {!isOwner ? <p className="text-gray-700">{t('scan.readOnly')}</p> : null}
      {disputes.isPending ? (
        <LoadingState />
      ) : disputes.isError ? (
        <ErrorState error={disputes.error} onRetry={() => disputes.refetch()} />
      ) : disputes.data.length === 0 ? (
        <EmptyState title={t('disputes.emptyTitle')} message={t('disputes.emptyMessage')} />
      ) : (
        <ul className="flex flex-col gap-3">
          {disputes.data.map((dispute) => (
            <DisputeCard key={dispute.id} dispute={dispute} isOwner={isOwner} />
          ))}
        </ul>
      )}
    </section>
  );
}
