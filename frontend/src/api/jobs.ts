import type { JobSnapshot, ReviewEvent, ReviewRequest } from '../types/events'

export class ApiError extends Error {
  status: number
  retryAfter?: number

  constructor(message: string, status: number, retryAfter?: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.retryAfter = retryAfter
  }
}

function detailMessage(body: unknown): string {
  if (typeof body === 'object' && body !== null && 'detail' in body) {
    const detail = (body as { detail?: unknown }).detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: string }
      if (typeof first?.msg === 'string') return first.msg
    }
  }
  return ''
}

async function parseError(res: Response): Promise<unknown> {
  try {
    return await res.json()
  } catch {
    return null
  }
}

export async function createJob(payload: ReviewRequest): Promise<JobSnapshot> {
  const res = await fetch('/api/review/jobs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })

  if (!res.ok) {
    const body = await parseError(res)
    if (res.status === 429) {
      const headerRetry = Number(res.headers.get('Retry-After'))
      const detail = (body as { detail?: { retry_after?: number } } | null)?.detail
      const retryAfter =
        Number.isFinite(headerRetry) && headerRetry > 0
          ? headerRetry
          : typeof detail?.retry_after === 'number'
            ? detail.retry_after
            : undefined
      throw new ApiError(
        `审查队列已满，请${retryAfter ? ` ${retryAfter} 秒后` : '稍后'}重试`,
        429,
        retryAfter,
      )
    }
    throw new ApiError(detailMessage(body) || `请求失败（${res.status}）`, res.status)
  }
  return (await res.json()) as JobSnapshot
}

export async function cancelJob(jobId: string): Promise<JobSnapshot> {
  const res = await fetch(`/api/review/jobs/${encodeURIComponent(jobId)}`, { method: 'DELETE' })
  if (!res.ok) {
    const body = await parseError(res)
    throw new ApiError(detailMessage(body) || `取消失败（${res.status}）`, res.status)
  }
  return (await res.json()) as JobSnapshot
}

export interface JobSubscriptionHandlers {
  onEvent: (event: ReviewEvent) => void
  onConnectionChange?: (state: 'connected' | 'reconnecting') => void
}

/**
 * EventSource 只支持 GET；后端的新事件接口是 GET，
 * 且每条事件带 `id: <seq>`，断线重连时浏览器会自动发送 Last-Event-ID，
 * 后端从事件历史中重放缺失的 seq。
 */
export function subscribeJobEvents(
  jobId: string,
  handlers: JobSubscriptionHandlers,
): () => void {
  const url = `/api/review/jobs/${encodeURIComponent(jobId)}/events`
  const source = new EventSource(url)
  let closed = false

  const close = () => {
    if (closed) return
    closed = true
    source.close()
  }

  source.onopen = () => {
    if (!closed) handlers.onConnectionChange?.('connected')
  }
  source.onmessage = (message) => {
    if (closed) return
    try {
      const event = JSON.parse(message.data) as ReviewEvent
      handlers.onEvent(event)
    } catch {
      // 忽略损坏的单条事件
    }
  }
  source.onerror = () => {
    if (!closed) handlers.onConnectionChange?.('reconnecting')
  }

  return close
}
