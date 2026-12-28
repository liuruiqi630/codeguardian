import type { HistoryEntry } from '../lib/history'

interface Props {
  entries: HistoryEntry[]
  onRestore: (entry: HistoryEntry) => void
  onClear: () => void
}

function formatTime(ts: number): string {
  const date = new Date(ts)
  return date.toLocaleString('zh-CN', { hour12: false })
}

export function HistoryPanel({ entries, onRestore, onClear }: Props) {
  if (entries.length === 0) return null

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-3">
      <div className="flex items-center justify-between text-xs text-slate-400">
        <span>历史记录（本地保存，最多 10 条）</span>
        <button type="button" onClick={onClear} className="hover:text-red-300">
          清空
        </button>
      </div>

      <ul className="mt-2 max-h-48 space-y-1 overflow-auto">
        {entries.map((entry) => (
          <li key={entry.id}>
            <button
              type="button"
              onClick={() => onRestore(entry)}
              className="flex w-full items-center justify-between rounded px-2 py-1.5 text-left text-xs text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
            >
              <span className="truncate">
                {formatTime(entry.createdAt)} · {entry.code.split('\n').length} 行
              </span>
              <span className="ml-2 shrink-0 text-slate-600">
                {(entry.elapsedMs / 1000).toFixed(1)}s
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
