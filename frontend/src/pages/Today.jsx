import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client.js';
import { useAuth } from '../auth/AuthContext.jsx';
import ActionCard from '../components/ActionCard.jsx';
import AskBar from '../components/AskBar.jsx';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';

// Decorative gold coin, like the 3D coin in the reference banner. Pure CSS, hidden from screen readers.
function Coin() {
  return (
    <div aria-hidden="true" className="pointer-events-none absolute -right-2 -top-2">
      <div className="animate-float">
        <div className="flex h-20 w-20 items-center justify-center rounded-full bg-gradient-to-br from-gold-400 to-gold-600 shadow-float ring-4 ring-white/50">
          <div className="flex h-14 w-14 items-center justify-center rounded-full border-2 border-white/50 text-xl font-extrabold text-white/90">
            ₹
          </div>
        </div>
      </div>
    </div>
  );
}

// Requirement 24: the headline money number and one card per action.
export default function Today() {
  const t = useT();
  const { me } = useAuth();
  const name = me.data?.name ?? me.data?.username ?? '';
  const isOwner = me.data?.role === 'owner';
  const today = useQuery({ queryKey: ['actions-today'], queryFn: () => api('/actions/today') });

  return (
    <section className="flex flex-col gap-5">
      <div>
        <h1 className="text-xl font-bold tracking-tight">{t('today.title')}</h1>
        <p className="mt-0.5 text-ink-600">{t('today.greeting', { name })}</p>
      </div>
      <AskBar />
      {today.isPending ? (
        <LoadingState />
      ) : today.isError ? (
        <ErrorState error={today.error} onRetry={() => today.refetch()} />
      ) : (
        <>
          <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-cream to-cream-deep p-5 animate-sheet">
            <p className="max-w-[70%] text-xs font-medium text-ink-700">{t('today.headline')}</p>
            <p className="relative mt-3 font-display text-2xl font-extrabold tracking-tight">{rupees(today.data.headline) || rupees(0)}</p>
            <Coin />
          </div>
          {!isOwner ? <p className="text-ink-700">{t('scan.readOnly')}</p> : null}
          {today.data.actions.length === 0 ? (
            <EmptyState title={t('today.emptyTitle')} message={t('today.emptyMessage')} />
          ) : (
            <div className="flex flex-col gap-3">
              <h2 className="flex items-center gap-2 text-lg font-bold">
                {t('today.actions')}
                <span className="rounded-full bg-leaf-100 px-2.5 py-0.5 text-xs font-bold text-leaf-800">
                  {today.data.actions.length}
                </span>
              </h2>
              <ul className="flex flex-col gap-3">
                {today.data.actions.map((action, index) => (
                  <ActionCard key={action.id} action={action} isOwner={isOwner} index={index} />
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
