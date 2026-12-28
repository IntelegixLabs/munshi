import { Link, Navigate, Outlet, useLocation } from 'react-router-dom';
import { Bell, ChevronRight } from 'lucide-react';
import { useAuth } from '../auth/AuthContext.jsx';
import { useT } from '../i18n/index.jsx';
import BottomNav from './BottomNav.jsx';
import LanguageSwitch from './LanguageSwitch.jsx';
import { ErrorState, LoadingState } from './StateViews.jsx';

// Wraps every signed-in screen: redirects to login without a token, waits for
// the profile, then shows the header, the page and the bottom navigation.
export default function Layout() {
  const t = useT();
  const location = useLocation();
  const { isAuthenticated, me } = useAuth();

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }

  if (me.isPending) return <LoadingState />;
  if (me.isError) return <ErrorState error={me.error} onRetry={() => me.refetch()} />;

  // The header shows the shop's name. The username is only a fallback for a shop without one.
  const displayName = me.data?.shop?.name || me.data?.name || me.data?.username || '';
  const initial = (Array.from(displayName.trim())[0] ?? '?').toUpperCase();

  return (
    <div className="mx-auto min-h-screen max-w-md pb-32">
      <header className="sticky top-0 z-20 flex items-center justify-between gap-3 bg-white/85 px-4 pb-2 pt-[calc(0.75rem+env(safe-area-inset-top))] backdrop-blur-md">
        <Link
          to="/more"
          aria-label={t('nav.profile')}
          className="group flex min-w-0 items-center gap-2.5 rounded-full py-0.5 pr-2 transition active:scale-[0.97]"
        >
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-leaf-300 to-leaf-600 text-base font-bold text-white shadow-green transition-transform duration-300 group-hover:scale-105">
            {initial}
          </span>
          <span className="flex min-w-0 flex-col leading-tight">
            <span className="text-xs font-medium text-ink-600">{t('app.name')}</span>
            <span className="flex items-center gap-0.5 truncate text-sm font-bold" aria-hidden="true">
              {displayName}
              <ChevronRight
                size={16}
                strokeWidth={2.2}
                className="shrink-0 text-ink-500 transition-transform duration-200 group-hover:translate-x-0.5"
              />
            </span>
          </span>
        </Link>
        <div className="flex shrink-0 items-center gap-2">
          <LanguageSwitch pill />
          <Link
            to="/notifications"
            aria-label={t('nav.notifications')}
            className="flex h-11 w-11 items-center justify-center rounded-full bg-canvas text-ink transition duration-200 hover:bg-ink-100 active:scale-90"
          >
            <Bell size={20} strokeWidth={1.8} aria-hidden="true" />
          </Link>
        </div>
      </header>
      {/* Keyed by path so every screen eases in when you move between them. */}
      <main key={location.pathname} className="animate-rise px-4 py-3">
        <Outlet />
      </main>
      <BottomNav />
    </div>
  );
}
