import { useCallback, useEffect, useRef, useState } from 'react'
import { cancelJob, createJob, subscribeJobEvents } from '../api/jobs'
import type { ReviewEvent, ReviewRequest } from '../types/events'

export type Status = 'idle' | 'submitting' | 'queued' | 'running' | 'done' | 'error' | 'cancelled'
export type ConnectionState = 'idle' | 'connected' | 'reconnecting'

export interface NodeState {
  node: string
  kind: string
  message: string
  elapsed_ms: number
  content: string
}

export interface ReviewState {
  status: Status
  model: string
  nodes: NodeState[]
  report: string
  error: string
  elapsed_ms: number
  startedAt: number
  jobId: string | null
  queuePosition: number | null
  connection: ConnectionState
}

const initial: ReviewState = {
  status: 'idle',
  model: '',
  nodes: [],
  report: '',
  error: '',
  elapsed_ms: 0,
  startedAt: 0,
  jobId: null,
  queuePosition: null,
  connection: 'idle',
}

function snapshotToStatus(status: string): Status {
  if (status === 'running' || status === 'done' || status === 'error' || status === 'cancelled') {
    return status
  }
  return 'queued'
}

export function useReview() {
  const [state, setState] = useState<ReviewState>(initial)
  const subscriptionRef = useRef<(() => void) | null>(null)
  const jobIdRef = useRef<string | null>(null)
  const startingRef = useRef(false)

  const closeSubscription = useCallback(() => {
    subscriptionRef.current?.()
    subscriptionRef.current = null
  }, [])

  useEffect(() => {
    return () => closeSubscription()
  }, [closeSubscription])

  const handleEvent = useCallback(
    (event: ReviewEvent) => {
      if (
        event.type === 'done' ||
        (event.type === 'error' && event.code === 'event_history_expired')
      ) {
        closeSubscription()
      }

      setState((prev) => {
        switch (event.type) {
          case 'queued':
            return {
              ...prev,
              status: 'queued',
              queuePosition: event.queue_position,
              connection: 'connected',
            }
          case 'started':
            return {
              ...prev,
              status: 'running',
              model: event.model,
              queuePosition: null,
              startedAt: Date.now(),
              connection: 'connected',
            }
          case 'node':
            return {
              ...prev,
              status: 'running',
              queuePosition: null,
              nodes: [
                ...prev.nodes,
                {
                  node: event.node,
                  kind: event.kind,
                  message: event.message,
                  elapsed_ms: event.elapsed_ms,
                  content: event.content,
                },
              ],
            }
          case 'report':
            return { ...prev, report: event.content }
          case 'error':
            if (event.code === 'event_history_expired') {
              return {
                ...prev,
                status: 'error',
                error: event.message,
                connection: 'idle',
              }
            }
            return { ...prev, error: event.message }
          case 'cancelled':
            return { ...prev, status: 'cancelled', queuePosition: null }
          case 'done': {
            const finalStatus: Status =
              event.status === 'error'
                ? 'error'
                : event.status === 'cancelled'
                  ? 'cancelled'
                  : 'done'
            return {
              ...prev,
              status: finalStatus,
              elapsed_ms: event.elapsed_ms,
              queuePosition: null,
              connection: 'idle',
              error:
                finalStatus === 'error' ? prev.error || '审查任务失败' : prev.error,
            }
          }
          default:
            return prev
        }
      })
    },
    [closeSubscription],
  )

  const start = useCallback(
    async (payload: ReviewRequest) => {
      if (startingRef.current) return
      startingRef.current = true
      closeSubscription()
      jobIdRef.current = null
      setState({ ...initial, status: 'submitting', startedAt: Date.now() })

      try {
        const snapshot = await createJob(payload)
        jobIdRef.current = snapshot.job_id
        setState((prev) => ({
          ...prev,
          jobId: snapshot.job_id,
          status: snapshotToStatus(snapshot.status),
          queuePosition: snapshot.queue_position ?? null,
          error: snapshot.error ?? '',
          connection: 'connected',
        }))

        // EventSource 自动携带 Last-Event-ID，后端按事件序号重放缺失事件。
        subscriptionRef.current = subscribeJobEvents(snapshot.job_id, {
          onEvent: handleEvent,
          onConnectionChange: (connection) =>
            setState((prev) => (prev.jobId ? { ...prev, connection } : prev)),
        })
      } catch (err) {
        setState((prev) => ({
          ...prev,
          status: 'error',
          error: err instanceof Error ? err.message : String(err),
          connection: 'idle',
        }))
      } finally {
        startingRef.current = false
      }
    },
    [closeSubscription, handleEvent],
  )

  const cancel = useCallback(async () => {
    const jobId = jobIdRef.current
    if (!jobId) return
    try {
      const snapshot = await cancelJob(jobId)
      setState((prev) => ({
        ...prev,
        status: snapshot.status === 'cancelled' ? 'cancelled' : prev.status,
        queuePosition: snapshot.queue_position ?? prev.queuePosition,
      }))
    } catch (err) {
      setState((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : String(err),
      }))
    }
  }, [])

  const reset = useCallback(() => {
    closeSubscription()
    jobIdRef.current = null
    setState(initial)
  }, [closeSubscription])

  return { state, start, cancel, reset }
}
