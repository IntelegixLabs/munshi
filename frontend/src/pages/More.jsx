import { Link } from 'react-router-dom';
import { CalendarClock, ChevronRight, FileText, LogOut, Package, Scale, Settings, TrendingUp, HandCoins } from 'lucide-react';
import { useAuth } from '../auth/AuthContext.jsx';
import { useT } from '../i18n/index.jsx';

// Requirement 25.2: GSTR-2B, Pay calendar, Disputes, Stock, Udhaar and Settings.
// Each entry gets a round tinted icon, like the quick actions in the reference.
export const MORE_ITEMS = [
  { to: '/more/gstr2b', labelKey: 'more.gstr2b', Icon: FileText, tint: 'bg-ocean-100 text-ocean-600' },
  { to: '/more/pay-calendar', labelKey: 'more.payCalendar', Icon: CalendarClock, tint: 'bg-leaf-100 text-leaf-700' },
  { to: '/more/disputes', labelKey: 'more.disputes', Icon: Scale, tint: 'bg-violet-100 text-violet-600' },
  { to: '/more/stock', labelKey: 'more.stock', Icon: Package, tint: 'bg-gold-100 text-gold-600' },
  { to: '/more/price-watch', labelKey: 'more.priceWatch', Icon: TrendingUp, tint: 'bg-coral-100 text-coral-600' },
  { to: '/more/udhaar', labelKey: 'more.udhaar', Icon: HandCoins, tint: 'bg-leaf-100 text-leaf-700' },
  { to: '/more/settings', labelKey: 'more.settings', Icon: Settings, tint: 'bg-ink-100 text-ink-700' },
];

export default function More() {
  const t = useT();
  const { logout } = useAuth();

  return (
    <section>
      <h1 className="text-xl font-bold tracking-tight">{t('more.title')}</h1>
      <ul className="mt-4 flex flex-col gap-2.5">
        {MORE_ITEMS.map(({ to, labelKey, Icon, tint }, index) => (
          <li
            key={to}
            style={{ '--i': index }}
            className="animate-rise [animation-delay:calc(var(--i,0)*50ms)]"
          >
            <Link
              to={to}
              className="group flex min-h-16 items-center gap-3 rounded-2xl bg-white px-3 text-sm font-semibold shadow-card transition duration-200 hover:bg-ink-50 active:scale-[0.98]"
            >
              <span aria-hidden="true" className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full ${tint}`}>
                <Icon size={20} strokeWidth={2} />
              </span>
              <span className="flex-1">{t(labelKey)}</span>
              <ChevronRight
                size={18}
                aria-hidden="true"
                className="text-ink-400 transition-transform duration-200 group-hover:translate-x-1"
              />
            </Link>
          </li>
        ))}
      </ul>
      <button type="button" className="btn-secondary mt-6 w-full gap-2 text-coral-600" onClick={logout}>
        <LogOut size={18} aria-hidden="true" />
        {t('more.signOut')}
      </button>
    </section>
  );
}
