import { useT } from '../i18n/index.jsx';
import { EmptyState } from './StateViews.jsx';

// Page frame for sections whose screens come in later phases. It shows the
// section title and an honest empty state; it fetches and invents nothing.
export default function SectionPage({ titleKey }) {
  const t = useT();
  return (
    <section>
      <h1 className="text-xl font-bold tracking-tight">{t(titleKey)}</h1>
      <EmptyState message={t('section.later')} />
    </section>
  );
}
