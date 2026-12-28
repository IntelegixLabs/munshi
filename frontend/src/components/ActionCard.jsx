import { Link } from 'react-router-dom';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Clock, FileSearch, HandCoins, PackageMinus, Scale, ShieldAlert, Sparkles, TrendingUp } from 'lucide-react';
import { api } from '../api/client.js';
import { errorMessageKey } from './StateViews.jsx';
import { useI18n } from '../i18n/index.jsx';
import { rupees } from '../lib/rupees.js';

// Where an action card leads. The backend gives a target kind; the routes live under /more.
export function actionLink(link) {
  if (!link) return null;
  if (link.target === 'bill' && link.id) return `/needs-a-look/${link.id}`;
  if (link.target === 'dispute') return '/more/disputes';
  if (link.route === '/pay-calendar') return '/more/pay-calendar';
  if (link.route === '/disputes') return '/more/disputes';
  if (link.route === '/price-watch') return '/more/price-watch';
  if (link.route === '/udhaar') return '/more/udhaar';
  if (link.route === '/stock') return '/more/stock';
  return link.route || null;
}

// One round icon per kind of action, tinted like the coin icons in the reference.
const TYPE_STYLE = {
  pay_overdue: { Icon: Clock, tint: 'bg-coral-100 text-coral-600' },
  credit_at_risk: { Icon: ShieldAlert, tint: 'bg-gold-100 text-gold-600' },
  open_dispute: { Icon: Scale, tint: 'bg-violet-100 text-violet-600' },
  review_bill: { Icon: FileSearch, tint: 'bg-ocean-100 text-ocean-600' },
  price_rise: { Icon: TrendingUp, tint: 'bg-coral-100 text-coral-600' },
  collect_udhaar: { Icon: HandCoins, tint: 'bg-leaf-100 text-leaf-700' },
  low_stock: { Icon: PackageMinus, tint: 'bg-gold-100 text-gold-600' },
};
const FALLBACK_STYLE = { Icon: Sparkles, tint: 'bg-ink-100 text-ink-700' };

// Returns a human-readable overdue age: "28 days overdue", "3 months overdue", "1 year overdue".
function overdueAge(dueDate, t) {
  if (!dueDate) return '';
  const due = new Date(`${dueDate}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.floor((today - due) / 86400000);
  if (days <= 0) return '';
  if (days < 30) {
    const key = days === 1 ? 'action.overdueAge.days' : 'action.overdueAge.days_plural';
    return t(key, { n: days });
  }
  const months = Math.floor(days / 30);
  if (months < 12) {
    const key = months === 1 ? 'action.overdueAge.months' : 'action.overdueAge.months_plural';
    return t(key, { n: months });
  }
  const years = Math.floor(months / 12);
  const key = years === 1 ? 'action.overdueAge.years' : 'action.overdueAge.years_plural';
  return t(key, { n: years });
}

function formatDate(value) {
  if (!value) return '';
  const date = new Date(`${value}T00:00:00`);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
}

// One thing that needs attention. Owners can mark it done or dismiss it; accountants only read.
export default function ActionCard({ action, isOwner, index = 0 }) {
  const { t, language } = useI18n();
  const queryClient = useQueryClient();
  const finish = useMutation({
    mutationFn: (verb) => api(`/actions/${action.id}/${verb}`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['actions-today'] }),
  });
  const pick = (value) => (value ? (language === 'hi' ? value.hi || value.en : value.en || value.hi) : '');
  const to = actionLink(action.link);
  const { Icon, tint } = TYPE_STYLE[action.type] ?? FALLBACK_STYLE;

  const isOverdue = action.type === 'pay_overdue';

  return (
    <li
      style={{ '--i': index }}
      className="card flex animate-rise flex-col gap-3 [animation-delay:calc(var(--i,0)*70ms)]"
    >
      <div className="flex items-start gap-3">
        <span
          aria-hidden="true"
          className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full ${tint}`}
        >
          <Icon size={20} strokeWidth={2} />
        </span>
        <div className="flex min-w-0 flex-1 flex-col">
          <span className="text-xs font-medium text-ink-600">{t(`action.type.${action.type}`)}</span>
          <p className="text-sm font-bold leading-snug">{pick(action.title)}</p>
        </div>
        {action.amount !== null && action.amount !== undefined ? (
          <span className="shrink-0 text-base font-extrabold">{rupees(action.amount)}</span>
        ) : null}
      </div>

      {isOverdue ? (
        <div className="flex flex-col gap-0.5 text-sm">
          {action.bill_number ? (
            <p className="font-medium text-ink-800">
              {t('action.billNo', { number: action.bill_number })}
            </p>
          ) : null}
          {action.due_date ? (
            <p className="text-xs text-ink-600">
              {t('action.due', { date: formatDate(action.due_date) })}
              {overdueAge(action.due_date, t) ? (
                <> &middot; <span className="font-semibold text-coral-600">{overdueAge(action.due_date, t)}</span></>
              ) : null}
            </p>
          ) : null}
        </div>
      ) : (
        <>
          {action.type === 'price_rise' ? (
            <div className="flex flex-col gap-0.5 text-sm text-ink-800">
              {pick(action.message).split('\n').filter(Boolean).map((line, i) => (
                <p key={i} className={i === 0 ? 'font-medium' : 'text-ink-600'}>{line}</p>
              ))}
            </div>
          ) : (
            <p className="text-ink-800">{pick(action.message)}</p>
          )}
          {action.due_date ? (
            <p className="w-fit rounded-full bg-cream px-3 py-1 text-xs font-semibold text-ink-800">
              {t('action.due', { date: action.due_date })}
            </p>
          ) : null}
        </>
      )}

      <div className="flex flex-wrap gap-2">
        {to ? (
          <Link to={to} className="btn-primary min-h-11 px-5 text-xs">
            {t('action.open')}
          </Link>
        ) : null}
        {action.whatsapp_url ? (
          <a
            href={action.whatsapp_url}
            target="_blank"
            rel="noopener noreferrer"
            className="btn-secondary min-h-11 px-5 text-xs"
          >
            {t('action.whatsapp')}
          </a>
        ) : null}
        {isOwner ? (
          <>
            <button
              type="button"
              className="btn-secondary min-h-11 px-5 text-xs"
              disabled={finish.isPending}
              onClick={() => finish.mutate('complete')}
            >
              {t('action.done')}
            </button>
            <button
              type="button"
              className="min-h-11 rounded-2xl px-4 text-xs font-semibold text-ink-600 transition hover:bg-ink-50 active:scale-95 disabled:opacity-50"
              disabled={finish.isPending}
              onClick={() => finish.mutate('dismiss')}
            >
              {t('action.dismiss')}
            </button>
          </>
        ) : null}
      </div>
      {finish.error ? (
        <p role="alert" className="font-medium text-coral-600">
          {t(errorMessageKey(finish.error))}
        </p>
      ) : null}
    </li>
  );
}
