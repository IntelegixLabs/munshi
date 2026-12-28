import { useRef, useState } from 'react';
import { NavLink } from 'react-router-dom';
import { BookOpen, House, ScanLine } from 'lucide-react';
import { useT } from '../i18n/index.jsx';

// A floating pill with three icon buttons inside it: Today, Scan (filled blue) and Books.
// The names are not drawn on screen; each link carries its name as aria-label.
// "Needs a look" and notifications live behind the bell in the header; "More" behind the profile circle.
export const NAV_ITEMS = [
  { to: '/', labelKey: 'nav.today', Icon: House, end: true },
  { to: '/scan', labelKey: 'nav.scan', Icon: ScanLine, primary: true },
  { to: '/books', labelKey: 'nav.books', Icon: BookOpen },
];

const RIPPLE_MS = 800; // a little longer than --animate-ripple (0.7 s) in index.css

// A link that shows a ripple from the point that was tapped. A keyboard press ripples from the centre.
function RippleLink({ children, className, ...props }) {
  const [ripples, setRipples] = useState([]);
  const nextId = useRef(0);

  const start = (event, centered) => {
    const rect = event.currentTarget.getBoundingClientRect();
    // Big enough to reach the farthest corner from any tap point.
    const size = Math.hypot(rect.width, rect.height) * 2;
    const x = centered ? rect.width / 2 : event.clientX - rect.left;
    const y = centered ? rect.height / 2 : event.clientY - rect.top;
    nextId.current += 1;
    const ripple = { id: nextId.current, size, left: x - size / 2, top: y - size / 2 };
    setRipples((current) => [...current, ripple]);
    // Take it out once the animation (0.7 s) is over, so finished ripples do not pile up.
    setTimeout(() => setRipples((current) => current.filter((item) => item.id !== ripple.id)), RIPPLE_MS);
  };

  return (
    <NavLink
      {...props}
      className={className}
      onPointerDown={(event) => start(event, false)}
      onClick={(event) => {
        if (event.detail === 0) start(event, true); // Enter or Space, no pointer
      }}
    >
      {children}
      {ripples.map((ripple) => (
        <span
          key={ripple.id}
          aria-hidden="true"
          className="pointer-events-none absolute animate-ripple rounded-full bg-white"
          style={{ left: ripple.left, top: ripple.top, width: ripple.size, height: ripple.size }}
        />
      ))}
    </NavLink>
  );
}

const BUTTON = 'relative flex h-12 items-center justify-center overflow-hidden rounded-full transition duration-300 ease-out active:scale-90';

export default function BottomNav() {
  const t = useT();
  return (
    <nav
      aria-label={t('nav.label')}
      className="fixed bottom-[calc(1rem+env(safe-area-inset-bottom))] left-1/2 z-10 w-fit -translate-x-1/2 animate-rise rounded-full bg-white p-1.5 shadow-float ring-1 ring-ink-900/5"
    >
      <ul className="flex items-center gap-3">
        {NAV_ITEMS.map(({ to, labelKey, Icon, end, primary }) => (
          <li key={to} className={`flex flex-none justify-center`}>
            {primary ? (
              <RippleLink
                to={to}
                end={end}
                aria-label={t(labelKey)}
                className={`${BUTTON} w-12 bg-gradient-to-br from-blue-400 to-blue-600 text-white hover:from-blue-500 hover:to-blue-700`}
              >
                <Icon size={24} strokeWidth={1.9} aria-hidden="true" />
              </RippleLink>
            ) : (
              <NavLink
                to={to}
                end={end}
                aria-label={t(labelKey)}
                className={({ isActive }) =>
                  `${BUTTON} px-6 ${isActive ? 'bg-blue-50 text-blue-500' : 'bg-transparent text-ink-500 hover:bg-ink-50 hover:text-ink-800'}`
                }
              >
                {({ isActive }) => (
                  <Icon size={24} strokeWidth={isActive ? 2.2 : 1.8} aria-hidden="true" />
                )}
              </NavLink>
            )}
          </li>
        ))}
      </ul>
    </nav>
  );
}
