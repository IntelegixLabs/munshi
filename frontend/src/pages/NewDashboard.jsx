import { useMemo, useState } from 'react';
import {
  ArrowLeftRight,
  BarChart3,
  Bell,
  BookOpen,
  ChevronDown,
  FileText,
  Home,
  Mail,
  PieChart,
  Search,
  UserRound,
  Wallet,
} from 'lucide-react';
import HeroIllustration from './newDashboard/HeroIllustration.jsx';
import InvestmentChart from './newDashboard/InvestmentChart.jsx';

const NAV = [
  { id: 'home', label: 'Home', Icon: Home },
  { id: 'wallet', label: 'Wallet', Icon: Wallet },
  { id: 'analytics', label: 'Analytics', Icon: BarChart3 },
  { id: 'portfolio', label: 'Portfolio', Icon: PieChart },
  { id: 'reports', label: 'Reports', Icon: FileText },
];

const STATS = [
  { eyebrow: 'Net Volume $234k', value: '$2370.45k', caption: 'Portfolio value' },
  { eyebrow: '2 Investment 2 Start up', value: '$10.07x', caption: 'Net multiple' },
  { eyebrow: '+150%', value: '$10.07x', caption: 'Net multiple' },
];

const TRANSFERS = ['Domestic Transfer', 'Internal Banking', 'Local Transfer'];

const ACTIVITIES = [
  { id: 1, title: 'A Transfer of $54374', meta: 'A book - q3\'21 - Report', Icon: ArrowLeftRight, tint: '#FBD9C9', fg: '#E4572E' },
  { id: 2, title: 'New Report from A-Book', meta: 'A book - q3\'21 - Report', Icon: FileText, tint: '#F9D0DD', fg: '#D6336C' },
  { id: 3, title: 'Personal Record', meta: 'Portfolio Value $70k', Icon: UserRound, tint: '#CDEBE7', fg: '#1E8E96' },
  { id: 4, title: 'Quarterly Statement', meta: 'A book - q4\'21 - Statement', Icon: BookOpen, tint: '#DCD9F7', fg: '#4F46E5' },
  { id: 5, title: 'A Transfer of $12980', meta: 'Local - q4\'21 - Report', Icon: ArrowLeftRight, tint: '#FDEBB5', fg: '#B7860B' },
];

const PARTICIPANTS = [
  { initials: 'AK', bg: '#F2A58E' },
  { initials: 'RM', bg: '#6FB1EE' },
  { initials: 'SD', bg: '#D6336C' },
];

function Sparkline({ color, d }) {
  return (
    <svg viewBox="0 0 64 24" className="h-6 w-16" aria-hidden="true">
      <path d={d} fill="none" stroke={color} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Logo() {
  return (
    <svg viewBox="0 0 24 28" className="h-7 w-6 text-white" role="img" aria-label="Logo">
      <rect x="3" y="2" width="18" height="14" rx="7" fill="none" stroke="currentColor" strokeWidth="4" />
      <rect x="3" y="21" width="18" height="5" rx="1" fill="currentColor" />
    </svg>
  );
}

function Toggle({ checked, onChange, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-[22px] w-[34px] shrink-0 rounded-full transition-colors ${checked ? 'bg-[#1FA3A8]' : 'bg-[#C9C9D9]'}`}
    >
      <span
        className={`absolute top-[3px] h-4 w-4 rounded-full bg-white shadow transition-all ${checked ? 'left-[15px]' : 'left-[3px]'}`}
      />
    </button>
  );
}

export default function NewDashboard() {
  const [activeNav, setActiveNav] = useState('home');
  const [query, setQuery] = useState('');
  const [transfer, setTransfer] = useState(null);
  const [notify, setNotify] = useState(true);
  const [showAll, setShowAll] = useState(false);

  const activities = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q ? ACTIVITIES.filter((a) => `${a.title} ${a.meta}`.toLowerCase().includes(q)) : ACTIVITIES;
    return showAll || q ? list : list.slice(0, 3);
  }, [query, showAll]);

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-[#EDEDF0] font-sans text-[#14143A] lg:p-6 xl:p-10">
      <div className="mx-auto flex min-h-full max-w-[1480px] flex-col bg-white shadow-[0_30px_60px_-20px_rgba(20,20,60,0.25)] lg:min-h-[640px] lg:flex-row">
        {/* sidebar */}
        <nav aria-label="Main" className="flex shrink-0 items-center gap-1 bg-[#0B0B45] px-3 py-2 lg:w-[72px] lg:flex-col lg:items-stretch lg:gap-0 lg:p-0">
          <div className="flex h-12 w-12 items-center justify-center lg:h-[90px] lg:w-full lg:pt-1">
            <Logo />
          </div>
          <ul className="flex flex-1 items-center justify-center gap-1 lg:mt-[142px] lg:flex-none lg:flex-col lg:items-stretch lg:gap-0">
            {NAV.map(({ id, label, Icon }) => {
              const active = id === activeNav;
              return (
                <li key={id}>
                  <button
                    type="button"
                    aria-label={label}
                    aria-current={active ? 'page' : undefined}
                    title={label}
                    onClick={() => setActiveNav(id)}
                    className={`flex h-11 w-11 items-center justify-center transition-colors lg:h-[56px] lg:w-full ${
                      active ? 'bg-white/10 text-white' : 'text-[#8E8EC4] hover:text-white'
                    }`}
                  >
                    <Icon size={18} strokeWidth={1.7} aria-hidden="true" />
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="grid min-w-0 flex-1 grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(300px,340px)] lg:grid-rows-[auto_1fr]">
          {/* top-left: search + stats + cards (cream) */}
          <div className="flex flex-col bg-[#FFF3CC] lg:col-start-1 lg:row-start-1">
            <div className="px-5 pt-5 sm:px-12 lg:pt-[18px]">
              <label className="flex items-center gap-3">
                <Search size={18} strokeWidth={1.8} aria-hidden="true" />
                <span className="sr-only">Search</span>
                <input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search by account, date, category or amount"
                  className="w-full bg-transparent text-xs font-medium placeholder:text-[#14143A] focus:outline-none focus-visible:outline-none"
                />
              </label>
            </div>

            <dl className="mt-8 grid grid-cols-1 gap-6 px-5 sm:grid-cols-3 sm:gap-0 sm:px-12">
              {STATS.map((s, i) => (
                <div key={i} className={`sm:px-5 ${i === 0 ? 'sm:pl-0' : 'sm:border-l sm:border-[#14143A]/10'}`}>
                  <dt className="text-[11px] font-medium text-[#6B6B80]">{s.eyebrow}</dt>
                  <dd className="mt-1 text-[22px] font-extrabold leading-tight">{s.value}</dd>
                  <dd className="text-[11px] text-[#6B6B80]">{s.caption}</dd>
                </div>
              ))}
            </dl>

            <div className="mt-10 grid grid-cols-1 sm:grid-cols-3 sm:items-end">
              <article className="relative z-30 flex min-h-[120px] flex-col justify-between bg-[#3D38C4] p-5 text-white shadow-[8px_10px_24px_rgba(11,11,69,0.3)] sm:h-[140px]">
                <div>
                  <p className="text-[19px] font-semibold">$1,876.00</p>
                  <p className="text-xs text-white/60">Income</p>
                </div>
                <div className="flex justify-end">
                  <Sparkline color="#35C2B8" d="M2 18 C8 20 12 8 18 10 C24 12 26 3 32 4 C38 5 40 16 46 16 C52 16 56 12 62 14" />
                </div>
              </article>
              <article className="relative z-20 flex min-h-[110px] flex-col justify-between bg-[#3F3AC8] p-5 text-white shadow-[8px_10px_24px_rgba(11,11,69,0.3)] sm:h-[102px]">
                <div>
                  <p className="text-[19px] font-semibold">$1,876.00</p>
                  <p className="text-xs text-white/60">Expences</p>
                </div>
                <div className="absolute bottom-3 right-5">
                  <Sparkline color="#F5C842" d="M2 14 C6 8 10 16 16 10 C20 6 24 14 30 12 C34 10 36 4 42 8 C48 12 52 6 62 10" />
                </div>
              </article>
              <article className="relative z-10 flex min-h-[90px] flex-col justify-center bg-[#4B4BC9] p-5 text-white sm:h-[64px] sm:pl-8">
                <p className="text-[17px] font-semibold">$1689.00</p>
                <p className="text-xs text-white/60">Total Savings</p>
              </article>
            </div>
          </div>

          {/* top-right: header + illustration (pink) */}
          <div className="relative flex flex-col bg-[#FBDCDD] lg:col-start-2 lg:row-start-1 lg:h-[338px]">
            <div className="flex items-center justify-end border-b border-white/0 px-4 py-3 lg:pt-4">
              <div className="flex items-center">
                <button type="button" aria-label="Messages" className="flex h-10 w-12 items-center justify-center border-r border-[#14143A]/10">
                  <Mail size={17} strokeWidth={1.7} aria-hidden="true" />
                </button>
                <button type="button" aria-label="Notifications, new" className="relative flex h-10 w-12 items-center justify-center border-r border-[#14143A]/10">
                  <Bell size={17} strokeWidth={1.7} aria-hidden="true" />
                  <span className="absolute right-3 top-2 h-2 w-2 rounded-full bg-[#F0524F]" />
                </button>
                <button type="button" className="flex items-center gap-2 pl-4 text-xs font-semibold" aria-label="Account menu, John Cherl">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-[#F2A33A] text-[10px] font-bold text-white">JC</span>
                  John Cherl
                  <ChevronDown size={12} aria-hidden="true" />
                </button>
              </div>
            </div>
            <div className="flex flex-1 items-end justify-center overflow-hidden px-4">
              <HeroIllustration className="h-auto max-h-[250px] w-full max-w-[330px]" />
            </div>
          </div>

          {/* bottom-left: transfers, investment, notify */}
          <div className="bg-[#FBFBFD] px-5 pb-8 pt-10 sm:px-8 lg:col-start-1 lg:row-start-2 lg:pl-6 lg:pr-0">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 sm:gap-0 sm:pl-0 lg:pl-0">
              {TRANSFERS.map((name) => (
                <button
                  key={name}
                  type="button"
                  aria-pressed={transfer === name}
                  onClick={() => setTransfer(transfer === name ? null : name)}
                  className={`flex items-center justify-center gap-3 border bg-white py-4 text-xs font-semibold transition-colors sm:-ml-px ${
                    transfer === name ? 'border-[#4F46E5] bg-[#F4F3FF]' : 'border-[#ECECF3] hover:bg-[#F8F8FC]'
                  }`}
                >
                  <ArrowLeftRight size={16} strokeWidth={2.2} className="text-[#4F46E5]" aria-hidden="true" />
                  {name}
                </button>
              ))}
            </div>

            <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] md:gap-0">
              <InvestmentChart />

              <section className="border border-[#ECECF3] bg-white p-4 md:-ml-px" aria-label="Notify me">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="text-xs font-bold">Notify Me</h2>
                  <Toggle checked={notify} onChange={setNotify} label="Notify me" />
                </div>
                <p className="mt-5 text-[10px] text-[#6B6B80]">2 March 2022 | 3:45 pm</p>
                <p className="mt-1 text-[13px] font-bold">Money Management</p>
                <p className="mt-6 text-[10px] text-[#6B6B80]">Participants</p>
                <div className="mt-2 flex items-center">
                  {PARTICIPANTS.map((p) => (
                    <span
                      key={p.initials}
                      className="-mr-1.5 flex h-7 w-7 items-center justify-center rounded-full border-2 border-white text-[9px] font-bold text-white"
                      style={{ background: p.bg }}
                    >
                      {p.initials}
                    </span>
                  ))}
                  <span className="ml-3 flex h-7 w-7 items-center justify-center rounded-full bg-[#ECEBFB] text-[9px] font-bold text-[#4F46E5]">10+</span>
                </div>
                {!notify && <p className="mt-3 text-[10px] text-[#9B9BB4]">Reminders are off for this event.</p>}
              </section>
            </div>
          </div>

          {/* bottom-right: activities */}
          <aside className="bg-[#FBFBFD] px-5 pb-8 pt-10 sm:px-8 lg:col-start-2 lg:row-start-2 lg:px-8" aria-labelledby="activities-title">
            <div className="flex items-center justify-between">
              <h2 id="activities-title" className="text-lg font-bold">
                Activites
              </h2>
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                aria-expanded={showAll}
                className="rounded-full border border-[#14143A]/20 bg-white px-4 py-1.5 text-[11px] font-semibold hover:bg-[#F4F3FF]"
              >
                {showAll ? 'Show less' : 'View All'}
              </button>
            </div>

            {activities.length === 0 ? (
              <p className="mt-8 text-xs text-[#6B6B80]">No activity matches "{query}".</p>
            ) : (
              <ul className="mt-5">
                {activities.map(({ id, title, meta, Icon, tint, fg }) => (
                  <li key={id} className="flex items-center gap-4 border-b border-[#ECECF3] py-5 last:border-b-0">
                    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full" style={{ background: tint, color: fg }}>
                      <Icon size={18} strokeWidth={1.9} aria-hidden="true" />
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-xs font-bold">{title}</p>
                      <p className="mt-1 truncate text-[11px] text-[#9B9BB4]">{meta}</p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </aside>
        </div>
      </div>
    </div>
  );
}
