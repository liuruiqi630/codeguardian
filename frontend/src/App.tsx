import { useEffect, useRef, useState } from 'react'
import { CodeInput } from './components/CodeInput'
import { HistoryPanel } from './components/HistoryPanel'
import { ReportView } from './components/ReportView'
import { RunControls } from './components/RunControls'
import { StatusBadge } from './components/StatusBadge'
import { Timeline } from './components/Timeline'
import { useReview } from './hooks/useReview'
import { clearHistory, loadHistory, pushHistory, type HistoryEntry } from './lib/history'

const SAMPLE = `import subprocess

def login(username, password):
    pwd = '123456'
    query = "SELECT * FROM users WHERE name='" + username + "'"
    cursor.execute(query)
    subprocess.run("echo " + username, shell=True)
    return True
`

export default function App() {
  const { state, start, cancel } = useReview()
  const [code, setCode] = useState(SAMPLE)
  const [baseCode, setBaseCode] = useState('')
  const [useDiff, setUseDiff] = useState(false)
  const [history, setHistory] = useState<HistoryEntry[]>(() => loadHistory())
  const [restored, setRestored] = useState<HistoryEntry | null>(null)
  const savedKey = useRef('')

  const busy =
    state.status === 'submitting' || state.status === 'queued' || state.status === 'running'
  const report = state.report || restored?.report || ''

  const onRun = () => {
    if (!code.trim() || busy) return
    setRestored(null)
    savedKey.current = ''
    void start({
      code,
      base_code: useDiff && baseCode.trim() ? baseCode : undefined,
    })
  }

  useEffect(() => {
    if (state.status !== 'done' || !state.report) return
    const key = `${state.elapsed_ms}:${state.report.length}`
    if (savedKey.current === key) return
    savedKey.current = key
    setHistory(
      pushHistory({
        id: crypto.randomUUID(),
        createdAt: Date.now(),
        model: state.model,
        elapsedMs: state.elapsed_ms,
        code,
        report: state.report,
      }),
    )
  }, [state.status, state.report, state.elapsed_ms, state.model, code])

  return (
    <div className="min-h-screen bg-slate-950 text-slate-200">
      <header className="border-b border-slate-800 bg-slate-900/40">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-4">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">🛡️ CodeGuardian</h1>
            <p className="text-xs text-slate-500">本地代码审查 · 静态事实 + 双智能体解释</p>
          </div>
          <StatusBadge />
        </div>
      </header>

      <main className="mx-auto grid max-w-7xl gap-4 px-4 py-5 lg:grid-cols-2">
        <section className="flex flex-col gap-3">
          <CodeInput
            code={code}
            onChange={setCode}
            disabled={busy}
            useDiff={useDiff}
            onUseDiffChange={setUseDiff}
            baseCode={baseCode}
            onBaseCodeChange={setBaseCode}
          />
          <RunControls
            status={state.status}
            canRun={!!code.trim() && !busy}
            onRun={onRun}
            onCancel={cancel}
          />
          <Timeline
            nodes={state.nodes}
            status={state.status}
            startedAt={state.startedAt}
            queuePosition={state.queuePosition}
            connection={state.connection}
          />
          <HistoryPanel
            entries={history}
            onRestore={(entry) => {
              setCode(entry.code)
              setRestored(entry)
            }}
            onClear={() => {
              clearHistory()
              setHistory([])
            }}
          />
        </section>

        <section className="flex min-h-[420px] flex-col gap-3">
          {state.error && (
            <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-300">
              {state.error}
            </div>
          )}

          {report ? (
            <>
              <ReportView report={report} />
              <p className="text-xs text-slate-500">
                {state.status === 'done'
                  ? `总耗时 ${(state.elapsed_ms / 1000).toFixed(1)}s`
                  : restored
                    ? '历史记录回放'
                    : ''}
              </p>
            </>
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center rounded-lg border border-dashed border-slate-800 text-center">
              <p className="text-sm text-slate-400">
                {state.status === 'submitting'
                  ? '正在提交任务…'
                  : state.status === 'queued'
                    ? `排队中${state.queuePosition !== null ? `（当前第 ${state.queuePosition} 位）` : '…'}`
                    : state.status === 'running'
                      ? '正在审查，结果将逐段出现…'
                      : state.status === 'cancelled'
                        ? '任务已取消，可修改代码后重新提交'
                        : state.status === 'error'
                          ? '审查失败，请查看上方错误信息'
                          : '粘贴代码后点击「开始审查」'}
              </p>
              <p className="mt-2 max-w-xs text-xs text-slate-600">
                报告分为四段：确定性事实、模型解释、模型推测、运行统计
              </p>
            </div>
          )}
        </section>
      </main>

      <footer className="mx-auto max-w-7xl px-4 pb-8 text-xs text-slate-600">
        本工具由本地模型驱动，结论供参考，合入前请人工复核。
      </footer>
    </div>
  )
}
