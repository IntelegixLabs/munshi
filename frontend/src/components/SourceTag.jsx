import { Camera, Upload } from 'lucide-react';
import { useT } from '../i18n/index.jsx';

// How a bill came in: a photo taken in the app (Camera) or a file picked from the device (Upload).
export default function SourceTag({ source }) {
  const t = useT();
  if (source !== 'camera' && source !== 'upload') return null;
  const Icon = source === 'camera' ? Camera : Upload;
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-ink-100 px-2.5 py-0.5 text-xs font-semibold text-ink-800">
      <Icon aria-hidden="true" className="h-3 w-3" />
      {t(`bill.source.${source}`)}
    </span>
  );
}
