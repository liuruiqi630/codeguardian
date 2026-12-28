const STYLES: Record<string, string> = {
  Critical: 'border-red-500/40 bg-red-500/15 text-red-300',
  High: 'border-orange-500/40 bg-orange-500/15 text-orange-300',
  Medium: 'border-amber-500/40 bg-amber-500/15 text-amber-200',
  Low: 'border-sky-500/40 bg-sky-500/15 text-sky-300',
}

export function SeverityBadge({ level }: { level: string }) {
  const cls = STYLES[level] ?? 'border-slate-600 bg-slate-700/40 text-slate-300'
  return (
    <span className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-medium ${cls}`}>
      {level}
    </span>
  )
}
