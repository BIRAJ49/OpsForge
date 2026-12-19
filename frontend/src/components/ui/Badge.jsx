const toneMap = {
  cyan: 'border-cyan-400/35 bg-cyan-400/8 text-cyan-200',
  blue: 'border-cyan-400/35 bg-cyan-400/8 text-cyan-200',
  purple: 'border-cyan-400/35 bg-cyan-400/8 text-cyan-200',
  green: 'border-emerald-400/35 bg-emerald-400/8 text-emerald-200',
  amber: 'border-amber-400/40 bg-amber-400/8 text-amber-200',
  rose: 'border-rose-400/40 bg-rose-400/8 text-rose-200',
  slate: 'border-slate-800 bg-slate-950 text-slate-300',
}

export function Badge({ children, tone = 'slate', className = '' }) {
  return (
    <span className={`forge-badge inline-flex items-center border ${toneMap[tone] || toneMap.slate} ${className}`}>
      {children}
    </span>
  )
}
