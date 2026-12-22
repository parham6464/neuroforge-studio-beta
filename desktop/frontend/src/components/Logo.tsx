export function Logo({ size = 36, className = '' }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" className={className} role="img" aria-label="NeuroForge Studio Beta logo">
      <defs>
        <linearGradient id="nf-logo-grad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#4f7df3" />
          <stop offset="0.55" stopColor="#3158d8" />
          <stop offset="1" stopColor="#1b2b67" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="44" height="44" rx="12" fill="url(#nf-logo-grad)" />
      <path d="M14 34V15.5c0-1 1.2-1.5 1.9-.8L32 31.5V15" fill="none" stroke="#ffffff" strokeWidth="4.2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="35.5" cy="13" r="4.6" fill="#ffb347" />
      <circle cx="35.5" cy="13" r="1.8" fill="#fff7e8" />
    </svg>
  );
}
