import type { ReviewEvent, ReviewRequest } from '../types/events'

export interface StreamOptions {
  signal?: AbortSignal
  onEvent: (event: ReviewEvent) => void
}

/**
 * 浏览器 EventSource 只支持 GET，而接口是 POST，
 * 因此用 fetch + ReadableStream 手动按 \n\n 切分 SSE 帧。
 */
export async function streamReview(payload: ReviewRequest, options: StreamOptions): Promise<void> {
  const res = await fetch('/api/review/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal: options.signal,
  })

  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(normalizeError(res.status, text))
  }
  if (!res.body) {
    throw new Error('当前浏览器不支持流式响应')
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break

    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() ?? ''

    for (const part of parts) {
      const line = part.trim()
      if (!line || line.startsWith(':')) continue // ping 保活帧
      if (!line.startsWith('data: ')) continue
      try {
        options.onEvent(JSON.parse(line.slice(6)) as ReviewEvent)
      } catch {
        // 单条事件坏了不影响后续
      }
    }
  }
}

function normalizeError(status: number, body: string): string {
  if (status === 422) {
    try {
      const data = JSON.parse(body)
      const msg: string = data?.detail?.[0]?.msg ?? ''
      return `输入不合法：${msg || '请检查代码与参数'}`
    } catch {
      return '输入不合法（422）'
    }
  }
  if (status >= 500) return `服务异常（${status}），请检查容器日志`
  return `请求失败（${status}）`
}
