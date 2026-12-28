// Decorative flat illustration for the pink panel: a person on the phone with a
// report in hand, a candlestick chart and a rising arrow. Pure SVG, no assets.
const RED = '#F0524F';
const TEAL = '#1E8E96';

// [x, wickTop, wickBottom, bodyTop, bodyBottom, color]
const CANDLES = [
  [80, 100, 124, 106, 118, RED],
  [94, 108, 132, 114, 126, RED],
  [108, 86, 112, 92, 106, TEAL],
  [122, 94, 120, 100, 114, RED],
  [136, 70, 98, 76, 92, TEAL],
  [150, 76, 100, 82, 94, TEAL],
  [164, 62, 88, 68, 82, TEAL],
  [178, 78, 104, 84, 98, RED],
  [192, 66, 92, 72, 86, TEAL],
  [206, 74, 98, 80, 92, RED],
  [220, 56, 82, 62, 76, TEAL],
  [234, 44, 70, 50, 64, TEAL],
];

export default function HeroIllustration({ className = '' }) {
  return (
    <svg
      viewBox="0 0 311 270"
      className={className}
      role="img"
      aria-label="Illustration of an analyst on the phone reviewing a report beside a rising stock chart"
    >
      {/* candlesticks */}
      {CANDLES.map(([x, wt, wb, bt, bb, color]) => (
        <g key={x}>
          <line x1={x} x2={x} y1={wt} y2={wb} stroke={color} strokeWidth="1.6" />
          <rect x={x - 4} y={bt} width="8" height={bb - bt} rx="1" fill={color} />
        </g>
      ))}

      {/* rising arrow */}
      <polygon points="238,92 256,114 246,114 246,142 230,142 230,114 220,114" fill={RED} />

      {/* sticky notes */}
      <g>
        <rect x="104" y="128" width="26" height="22" rx="2" fill="#DCEBFA" />
        <line x1="109" x2="124" y1="136" y2="136" stroke="#8FB4DA" strokeWidth="1.4" />
        <line x1="109" x2="121" y1="142" y2="142" stroke="#8FB4DA" strokeWidth="1.4" />
        <rect x="232" y="168" width="26" height="22" rx="2" fill="#E4EEFA" />
        <line x1="237" x2="252" y1="176" y2="176" stroke="#8FB4DA" strokeWidth="1.4" />
        <line x1="237" x2="249" y1="182" y2="182" stroke="#8FB4DA" strokeWidth="1.4" />
      </g>

      {/* torso */}
      <path d="M84 250 C84 205 96 186 128 178 L190 178 C214 184 226 205 228 250 Z" fill="#6FB1EE" />
      <path d="M150 182 L172 182 L178 250 L146 250 Z" fill={RED} />
      <path d="M132 180 L152 196 L146 214 L128 190 Z" fill="#E8503F" opacity="0.9" />

      {/* neck and head */}
      <rect x="152" y="152" width="16" height="30" rx="6" fill="#E9917B" />
      <ellipse cx="160" cy="130" rx="19" ry="25" fill="#F2A58E" />
      <ellipse cx="141" cy="134" rx="4.5" ry="7" fill="#E9917B" />
      <path
        d="M140 126 C136 100 152 90 168 94 C184 98 184 112 180 124 C174 114 162 108 152 112 C146 114 142 118 140 126 Z"
        fill="#6A2F5B"
      />
      <path d="M168 94 C176 82 192 84 192 96 C192 104 186 108 182 108 Z" fill="#6A2F5B" />
      <circle cx="168" cy="130" r="1.6" fill="#3B1D3A" />
      <path d="M160 146 q6 4 11 0" stroke="#C86F5C" strokeWidth="1.6" fill="none" strokeLinecap="round" />

      {/* arm raised to the phone */}
      <path d="M214 250 C222 220 210 190 184 160" stroke="#6FB1EE" strokeWidth="26" fill="none" strokeLinecap="round" />
      <path d="M200 196 C194 182 188 172 182 160" stroke="#F2A58E" strokeWidth="14" fill="none" strokeLinecap="round" />
      <circle cx="198" cy="186" r="8" fill="#fff" stroke="#2A2A4A" strokeWidth="2" />
      <line x1="198" x2="198" y1="186" y2="181" stroke="#2A2A4A" strokeWidth="1.4" />
      <line x1="198" x2="202" y1="186" y2="187" stroke="#2A2A4A" strokeWidth="1.4" />
      <rect x="190" y="190" width="16" height="6" rx="2" fill="#2A2A4A" transform="rotate(-24 198 193)" />

      {/* phone receiver and cord */}
      <rect x="170" y="118" width="12" height="44" rx="6" fill="#F8C93C" transform="rotate(8 176 140)" />
      <path
        d="M180 160 C190 190 198 200 212 214 M212 214 C220 222 226 226 232 232"
        stroke="#F2C23A"
        strokeWidth="2"
        strokeDasharray="2 2.5"
        fill="none"
        strokeLinecap="round"
      />

      {/* arm with report */}
      <path d="M100 250 C96 226 98 204 104 188" stroke="#6FB1EE" strokeWidth="24" fill="none" strokeLinecap="round" />
      <g transform="rotate(-14 58 150)">
        <rect x="22" y="112" width="74" height="82" rx="2" fill="#fff" stroke="#E4E4EE" />
        <rect x="30" y="104" width="74" height="82" rx="2" fill="#FBFBFF" stroke="#E4E4EE" />
        {[120, 130, 140, 150, 160].map((y) => (
          <line key={y} x1="40" x2="92" y1={y} y2={y} stroke="#C9CBE0" strokeWidth="1.6" />
        ))}
      </g>
      <ellipse cx="102" cy="184" rx="9" ry="7" fill="#F2A58E" />

      {/* mug */}
      <g>
        <ellipse cx="50" cy="252" rx="21" ry="4" fill="#9FD5DA" />
        <path d="M34 232 L68 232 L65 250 Q51 256 37 250 Z" fill={TEAL} />
        <path d="M68 237 q10 1 8 8 q-2 5 -9 4" stroke={TEAL} strokeWidth="3" fill="none" />
        <ellipse cx="51" cy="232" rx="17" ry="3.5" fill="#62B7BE" />
      </g>

      {/* rotary telephone */}
      <g>
        <path d="M214 262 C214 238 232 228 250 228 C268 228 284 238 284 262 Z" fill="#F8C93C" />
        <ellipse cx="249" cy="246" rx="16" ry="12" fill="#fff" />
        <circle cx="249" cy="246" r="9" fill="#E34D6A" />
        <circle cx="249" cy="246" r="3.5" fill="#fff" />
        <path d="M212 262 L286 262" stroke="#E0AE1E" strokeWidth="3" strokeLinecap="round" />
      </g>
    </svg>
  );
}
