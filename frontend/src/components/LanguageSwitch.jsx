import { useLanguageSwitch } from '../api/language.js';
import { useT } from '../i18n/index.jsx';
import { LANGUAGES } from '../lib/session.js';
import { ErrorState } from './StateViews.jsx';

// Short labels for the round toggle in the header.
const PILL_LABELS = { en: 'EN', hi: 'हिं' };

// One-tap English / हिन्दी switch. Used on the login page, in the header and in Settings.
// `pill` renders the small round EN / ह toggle for the header.
export default function LanguageSwitch({ compact = false, pill = false }) {
  const t = useT();
  const { language, change, retry, mutation } = useLanguageSwitch();

  if (pill) {
    return (
      <div role="group" aria-label={t('lang.switchLabel')} className="inline-flex rounded-full bg-gray-100 p-0.5">
        {LANGUAGES.map((code) => {
          const active = code === language;
          return (
            <button
              key={code}
              type="button"
              aria-pressed={active}
              aria-label={t(`lang.${code}`)}
              onClick={() => change(code)}
              className={`h-10 min-w-10 rounded-full px-2 text-xs font-semibold transition-all duration-300 ease-out active:scale-90 ${
                active ? 'bg-gray-700 text-white shadow-sm' : 'text-gray-500 hover:text-gray-700'
              }`}
            >
              {PILL_LABELS[code]}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div>
      <div role="group" aria-label={t('lang.switchLabel')} className="inline-flex rounded-2xl bg-canvas p-1">
        {LANGUAGES.map((code) => {
          const active = code === language;
          return (
            <button
              key={code}
              type="button"
              aria-pressed={active}
              onClick={() => change(code)}
              className={`${compact ? 'min-h-10 px-4 text-xs' : 'min-h-12 px-5'} rounded-xl font-semibold transition-all duration-300 ease-out active:scale-95 ${
                active ? 'bg-leaf-400 text-ink shadow-green' : 'text-ink-700 hover:text-ink'
              }`}
            >
              {t(`lang.${code}`)}
            </button>
          );
        })}
      </div>
      {mutation.isPending ? <p className="mt-2 text-xs text-gray-600">{t('settings.saving')}</p> : null}
      {mutation.isError ? <ErrorState error={mutation.error} onRetry={retry} /> : null}
    </div>
  );
}
