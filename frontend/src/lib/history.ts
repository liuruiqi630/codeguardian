export interface HistoryEntry {
  id: string
  createdAt: number
  model: string
  elapsedMs: number
  code: string
  report: string
}

const KEY = 'codeguardian.history.v1'
const MAX_ENTRIES = 10
const MAX_REPORT_CHARS = 60_000
const MAX_CODE_CHARS = 20_000

export function loadHistory(): HistoryEntry[] {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as HistoryEntry[]) : []
  } catch {
    return []
  }
}

export function pushHistory(entry: HistoryEntry): HistoryEntry[] {
  const trimmed: HistoryEntry = {
    ...entry,
    code: entry.code.slice(0, MAX_CODE_CHARS),
    report: entry.report.slice(0, MAX_REPORT_CHARS),
  }
  const list = [trimmed, ...loadHistory()].slice(0, MAX_ENTRIES)

  try {
    localStorage.setItem(KEY, JSON.stringify(list))
    return list
  } catch {
    // 配额不足时逐条丢弃最旧记录
    for (let size = list.length - 1; size >= 1; size -= 1) {
      const smaller = list.slice(0, size)
      try {
        localStorage.setItem(KEY, JSON.stringify(smaller))
        return smaller
      } catch {
        // 继续缩小
      }
    }
    return []
  }
}

export function clearHistory(): void {
  try {
    localStorage.removeItem(KEY)
  } catch {
    // 忽略
  }
}
