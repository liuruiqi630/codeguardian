export type NodeKey = 'fetch_mcp' | 'security' | 'quality' | 'aggregate'

export type JobStatus = 'queued' | 'running' | 'done' | 'error' | 'cancelled'

export interface EventMeta {
  job_id?: string
  seq?: number
}

export interface QueuedEvent extends EventMeta {
  type: 'queued'
  job_id: string
  job_status: 'queued'
  queue_position: number
  message: string
}

export interface StartedEvent extends EventMeta {
  type: 'started'
  model: string
  message: string
  queue_wait_ms?: number
}

export interface NodeEvent extends EventMeta {
  type: 'node'
  node: NodeKey
  kind: string
  message: string
  content: string
  elapsed_ms: number
}

export interface ReportEvent extends EventMeta {
  type: 'report'
  node: 'aggregate'
  kind: 'report'
  message: string
  content: string
  elapsed_ms?: number
}

export interface ErrorEvent extends EventMeta {
  type: 'error'
  message: string
  code?: string
}

export interface CancelledEvent extends EventMeta {
  type: 'cancelled'
  job_id?: string
  message: string
}

export interface DoneEvent extends EventMeta {
  type: 'done'
  elapsed_ms: number
  status?: string
}

export type ReviewEvent =
  | QueuedEvent
  | StartedEvent
  | NodeEvent
  | ReportEvent
  | ErrorEvent
  | CancelledEvent
  | DoneEvent

export interface ReviewRequest {
  code: string
  base_code?: string
  diff?: string
  mode?: 'default' | 'full'
}

export interface JobSnapshot {
  job_id: string
  status: JobStatus
  queue_position: number | null
  created_at: number
  started_at: number | null
  finished_at: number | null
  elapsed_ms: number | null
  error: string | null
  last_seq?: number
}
