import { useEffect, useState } from 'react'
import type { ConnectionState, NodeState, Status } from '../hooks/useReview'

const STEPS: { key: string; label: string }[] = [
  { key: 'fetch_mcp', label: '静态扫描' },
  { key: 'security', label: '安全审查' },
  { key: 'quality', label: '质量审查' },
  { key: 'aggregate', label: '汇总报告' },
]

interface Props {
  nodes: NodeState[]
  status: Status
  startedAt: number
  queuePosition: number | null
  connection: ConnectionState
}

export function Timeline({ nodes, status, startedAt, queuePosition, connection }: Props) {
  const [now, setNow] = useState(Date.now())

  useEffect(() => {
    if (status !== 'running') return
    const timer = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(timer)
  }, [status])

  const done = new Set(nodes.map((node) => node.node))
  const elapsed = status === 'running' && startedAt ? (now - startedAt) / 1000 : 0

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
        <span>执行进度</span>
        <span className="flex items-center gap-3">
          {status === 'queued' && (
            <span className="text-amber-300">
              排队中{queuePosition !== null ? ` · 第 ${queuePosition} 位` : ''}
            </span>
          )}
          {status === 'running' && <span>{elapsed.toFixed(1)}s</span>}
          {connection === 'reconnecting' && (
            <span className="text-amber-400">连接中断，正在重连…</span>
          )}
        </span>
      </div>

      <ol className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-2 text-xs">
        {STEPS.map((step, index) => {
          const finished = done.has(step.key)
          const record = nodes.find((node) => node.node === step.key)
          const isLast = index === STEPS.length - 1

          return (
            <li key={step.key} className="flex items-center gap-2">
              <span
                className={`inline-flex h-5 w-5 items-center justify-center rounded-full border text-[10px] ${
                  finished
                    ? 'border-emerald-500/50 bg-emerald-500/20 text-emerald-300'
                    : status === 'running' || status === 'queued'
                      ? 'border-slate-600 text-slate-500'
                      : 'border-slate-700 text-slate-600'
                }`}
              >
                {finished ? '✓' : index + 1}
              </span>
              <span className={finished ? 'text-slate-200' : 'text-slate-500'}>{step.label}</span>
              {record && <span className="text-slate-600">{Math.round(record.elapsed_ms / 100) / 10}s</span>}
              {!isLast && <span className="text-slate-700">→</span>}
            </li>
          )
        })}
      </ol>
    </div>
  )
}
