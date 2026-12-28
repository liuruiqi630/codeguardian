import type { Status } from '../hooks/useReview'

interface Props {
  status: Status
  canRun: boolean
  onRun: () => void
  onCancel: () => void
}

export function RunControls({ status, canRun, onRun, onCancel }: Props) {
  const active = status === 'queued' || status === 'running'
  const submitting = status === 'submitting'

  return (
    <div className="flex items-center gap-3">
      {submitting ? (
        <button
          type="button"
          disabled
          className="rounded-lg bg-slate-700 px-5 py-2 text-sm font-semibold text-slate-400"
        >
          提交中…
        </button>
      ) : active ? (
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-2 text-sm font-medium text-red-300 transition hover:bg-red-500/20"
        >
          {status === 'queued' ? '取消排队' : '取消审查'}
        </button>
      ) : (
        <button
          type="button"
          onClick={onRun}
          disabled={!canRun}
          className="rounded-lg bg-sky-500 px-5 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-not-allowed disabled:bg-slate-700 disabled:text-slate-400"
        >
          开始审查
        </button>
      )}
      <span className="text-xs text-slate-500">
        {submitting
          ? '正在提交到审查队列…'
          : status === 'queued'
            ? '已进入队列，等待模型空闲，可随时取消'
            : status === 'running'
              ? '审查进行中，可随时取消'
              : '首次调用需加载模型，可能多等 30 秒'}
      </span>
    </div>
  )
}
