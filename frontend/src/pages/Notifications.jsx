import { NavLink } from 'react-router-dom';
import { EmptyState } from '../components/StateViews.jsx';
import { useT } from '../i18n/index.jsx';
import NeedsLook from './NeedsLook.jsx';

// The bell in the header opens this page. It has two tabs: Notifications and Needs a look.
// Each tab has its own address, so links to a bill's review page still return to the right tab.
// There is no notification system yet, so the first tab always shows an empty state.
const TABS = [
  { to: '/notifications', labelKey: 'nav.notifications' },
  { to: '/needs-a-look', labelKey: 'nav.needsLook' },
];

export default function Notifications({ tab }) {
  const t = useT();
  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-xl font-bold tracking-tight">{t('nav.notifications')}</h1>
      <nav aria-label={t('notifications.tabsLabel')} className="flex border-b border-gray-200">
        {TABS.map(({ to, labelKey }) => (
          <NavLink
            key={to}
            to={to}
            end
            className={({ isActive }) =>
              `min-h-12 flex-1 border-b-4 px-3 py-3 text-center font-semibold ${
                isActive ? 'border-leaf-500 text-ink' : 'border-transparent text-ink-600'
              }`
            }
          >
            {t(labelKey)}
          </NavLink>
        ))}
      </nav>
      {tab === 'needs-a-look' ? (
        <NeedsLook />
      ) : (
        <EmptyState title={t('notifications.emptyTitle')} message={t('notifications.emptyMessage')} />
      )}
    </section>
  );
}
