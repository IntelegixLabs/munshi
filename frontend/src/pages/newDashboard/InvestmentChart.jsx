import { useId, useMemo, useState } from 'react';
import { ChevronDown } from 'lucide-react';

// level: line height on a 0-30 scale. change: month-over-month % shown in the tooltip and bars.
const MONTHLY = [
  { label: 'Jan', level: 12, change: 3 },
  { label: 'Feb', level: 18, change: 6 },
  { label: 'Mar', level: 24, change: 8 },
  { label: 'Apr', level: 15, change: -9 },
  { label: 'May', level: 18, change: 3 },
  { label: 'Jun', level: 16, change: -2 },
  { label: 'Jul', level: 17, change: 1 },
  { label: 'Aug', level: 22, change: 5 },
  { label: 'Sep', level: 14, change: -8 },
  { label: 'Oct', level: 17, change: 3 },
  { label: 'Nov', level: 14, change: -3 },
  { label: 'Dec', level: 22, change: 8 },
];

function quarterly() {
  return [0, 1, 2, 3].map((q) => {
    const slice = MONTHLY.slice(q * 3, q * 3 + 3);
    return {
      label: `Q${q + 1}`,
      level: slice.reduce((s, m) => s + m.level, 0) / 3,
      change: slice.reduce((s, m) => s + m.change, 0),
    };
  });
}

const PERIODS = { Monthly: MONTHLY, Quarterly: quarterly() };
const AMOUNT_PER_LEVEL = 9.7642; // level 24 -> $234.34
const W = 600;
const H = 100;
const MAX_LEVEL = 30;
const Y_TICKS = [30, 20, 10, 0];

const money = (n) => `$${n.toFixed(2)}`;

// Smooth curve through the points (Catmull-Rom converted to cubic beziers).
function smoothPath(points) {
  const clampY = (y) => Math.min(H, Math.max(0, y));
  let d = `M${points[0][0]} ${points[0][1]}`;
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[i - 1] ?? points[i];
    const p1 = points[i];
    const p2 = points[i + 1];
    const p3 = points[i + 2] ?? p2;
    const c1x = p1[0] + (p2[0] - p0[0]) / 6;
    const c1y = clampY(p1[1] + (p2[1] - p0[1]) / 6);
    const c2x = p2[0] - (p3[0] - p1[0]) / 6;
    const c2y = clampY(p2[1] - (p3[1] - p1[1]) / 6);
    d += ` C${c1x} ${c1y} ${c2x} ${c2y} ${p2[0]} ${p2[1]}`;
  }
  return d;
}

export default function InvestmentChart() {
  const gradientId = useId();
  const [period, setPeriod] = useState('Monthly');
  const data = PERIODS[period];
  const n = data.length;
  const [activeRaw, setActive] = useState(2);
  const active = Math.min(activeRaw, n - 1);

  const { line, area, points } = useMemo(() => {
    const pts = data.map((d, i) => [((i + 0.5) / n) * W, H - (d.level / MAX_LEVEL) * H]);
    const path = smoothPath(pts);
    return { points: pts, line: path, area: `${path} L${pts[n - 1][0]} ${H} L${pts[0][0]} ${H} Z` };
  }, [data, n]);

  const current = data[active];
  const leftPct = ((active + 0.5) / n) * 100;
  const topPct = (points[active][1] / H) * 100;
  const flagOnLeft = active >= n / 2;

  const onPointerMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const idx = Math.floor(((e.clientX - rect.left) / rect.width) * n);
    setActive(Math.min(n - 1, Math.max(0, idx)));
  };

  return (
    <section className="border border-[#ECECF3] bg-white p-4" aria-labelledby="investment-title">
      <div className="flex items-center justify-between">
        <h2 id="investment-title" className="text-[15px] font-bold text-[#14143A]">
          Investment
        </h2>
        <label className="relative">
          <span className="sr-only">Chart period</span>
          <select
            value={period}
            onChange={(e) => {
              setPeriod(e.target.value);
              setActive(period === 'Monthly' ? 1 : 2);
            }}
            className="cursor-pointer appearance-none rounded-md bg-[#F3F3F8] py-1 pl-3 pr-7 text-[11px] font-medium text-[#3A3A5C]"
          >
            {Object.keys(PERIODS).map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
          <ChevronDown size={12} aria-hidden="true" className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2" />
        </label>
      </div>

      <div className="mt-3 flex gap-2">
        <div className="flex w-7 shrink-0 flex-col justify-between pt-6 pb-[18px] text-[8px] text-[#9B9BB4]" aria-hidden="true">
          {Y_TICKS.map((t) => (
            <span key={t} className="-my-1 leading-none">
              {String(t).padStart(2, '0')}%
            </span>
          ))}
        </div>

        <div className="min-w-0 flex-1">
          <div className="relative h-[130px] pt-6" onPointerMove={onPointerMove}>
            <div className="relative h-full">
              {/* gridlines */}
              {Y_TICKS.map((t) => (
                <div
                  key={t}
                  className="absolute inset-x-0 border-t border-dashed border-[#EEEEF5]"
                  style={{ top: `${100 - (t / MAX_LEVEL) * 100}%` }}
                />
              ))}

              <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full overflow-visible" aria-hidden="true">
                <defs>
                  <linearGradient id={gradientId} x1="0" x2="0" y1="0" y2="1">
                    <stop offset="0%" stopColor="#4F46E5" stopOpacity="0.22" />
                    <stop offset="100%" stopColor="#4F46E5" stopOpacity="0" />
                  </linearGradient>
                </defs>
                {data.map((d, i) => {
                  const slot = W / n;
                  const bw = Math.min(10, slot * 0.35);
                  const bh = Math.min(14, Math.abs(d.change) * 1.4);
                  return (
                    <rect
                      key={d.label}
                      x={(i + 0.5) * slot - bw / 2}
                      y={H - bh}
                      width={bw}
                      height={bh}
                      fill={i === active ? '#B9B5F2' : '#E6E4FA'}
                    />
                  );
                })}
                <path d={area} fill={`url(#${gradientId})`} />
                <path d={line} fill="none" stroke="#4F46E5" strokeWidth="1.6" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
              </svg>

              {/* active marker */}
              <div
                className="pointer-events-none absolute bottom-0 border-l border-dashed border-[#1FA3A8]"
                style={{ left: `${leftPct}%`, top: `${topPct}%` }}
              />
              <div
                className="pointer-events-none absolute h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[#1FA3A8] bg-white"
                style={{ left: `${leftPct}%`, top: `${topPct}%` }}
              />
              <div
                className="pointer-events-none absolute -top-[22px] whitespace-nowrap rounded-sm bg-[#1FA3A8] px-2 py-1 text-[9px] font-semibold text-white"
                style={{ left: `${leftPct}%`, transform: flagOnLeft ? 'translateX(-100%)' : 'none' }}
                role="status"
                aria-live="polite"
              >
                {money(current.level * AMOUNT_PER_LEVEL)} ({current.change}%)
              </div>
            </div>
          </div>

          <div className="mt-1 flex">
            {data.map((d, i) => (
              <button
                key={d.label}
                type="button"
                onMouseEnter={() => setActive(i)}
                onFocus={() => setActive(i)}
                onClick={() => setActive(i)}
                aria-label={`${d.label}: ${money(d.level * AMOUNT_PER_LEVEL)}`}
                className={`flex-1 py-1 text-center text-[8px] ${i === active ? 'font-bold text-[#14143A]' : 'text-[#9B9BB4]'}`}
              >
                {d.label}
              </button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
