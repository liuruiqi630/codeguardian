"""CodeGuardian API 入口：SSE 流式审查 + 有界任务调度 + 健康检查。

任务模型：
1. 所有审查任务进入全局有界 FIFO 队列；
2. asyncio.Semaphore 限制同时执行的审查数量（默认 1，保护单机 7B 模型）；
3. 队列满返回 429 + Retry-After；
4. 任务状态可查询，排队中的任务可取消；运行中的任务尽力取消。
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import suppress
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from agents import OLLAMA_BASE_URL, OLLAMA_MODEL, graph_app, initial_state
from jobs import Job, JobManager, QueueFullError

PING_INTERVAL = float(os.getenv("SSE_PING_INTERVAL", "15"))
MAX_ACTIVE_REVIEWS = max(1, int(os.getenv("MAX_ACTIVE_REVIEWS", "1")))
MAX_QUEUE_SIZE = max(1, int(os.getenv("MAX_QUEUE_SIZE", "10")))
RETRY_AFTER_SECONDS = max(1, int(os.getenv("RETRY_AFTER_SECONDS", "5")))
JOB_TTL_SECONDS = float(os.getenv("JOB_TTL_SECONDS", "600"))
EVENT_HISTORY_SIZE = max(10, int(os.getenv("EVENT_HISTORY_SIZE", "200")))

app = FastAPI(title="CodeGuardian API", version="1.1.0")

# 本地开发方便前端联调；生产环境请收敛为具体域名
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

job_manager = JobManager(
    max_active=MAX_ACTIVE_REVIEWS,
    max_queue_size=MAX_QUEUE_SIZE,
    retry_after=RETRY_AFTER_SECONDS,
    job_ttl=JOB_TTL_SECONDS,
    event_history_size=EVENT_HISTORY_SIZE,
)
app.add_event_handler("shutdown", job_manager.close)


class ReviewRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=20_000, description="待审查的源代码")
    base_code: str | None = Field(
        default=None, max_length=20_000, description="改动前的版本，服务端据此生成 unified diff"
    )
    diff: str | None = Field(
        default=None, max_length=200_000, description="直接传入 unified diff，优先级高于 base_code"
    )
    mode: str = Field(
        default="default",
        pattern="^(default|full)$",
        description="default：模型只看证据；full：允许小文件全文（可信度下降）",
    )


_NODE_META: dict[str, tuple[str, str]] = {
    "fetch_mcp": ("facts", "MCP 静态扫描完成"),
    "security": ("security", "安全审查完成"),
    "quality": ("quality", "质量审查完成"),
    "aggregate": ("report", "报告生成完成"),
}


def _sse(payload: dict[str, Any], event_id: int | None = None) -> str:
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    return prefix + "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"


def _to_event(chunk: dict[str, Any]) -> dict[str, Any] | None:
    for node, delta in chunk.items():
        if not isinstance(delta, dict) or not delta:
            continue
        kind, message = _NODE_META.get(node, (node, node))
        if node == "aggregate":
            return {
                "type": "report",
                "node": node,
                "kind": kind,
                "message": message,
                "content": delta.get("final_report", ""),
            }
        return {
            "type": "node",
            "node": node,
            "kind": kind,
            "message": message,
            "content": next(iter(delta.values()), ""),
        }
    return None


def _queue_full_error(exc: QueueFullError) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={
            "message": "审查队列已满，请稍后重试",
            "queue_depth": exc.queue_size,
            "retry_after": exc.retry_after,
        },
        headers={"Retry-After": str(exc.retry_after)},
    )


async def run_review_job(job: Job, emit) -> dict[str, Any]:
    """JobManager 的 runner：执行 LangGraph 并把节点事件写入任务事件队列。"""
    payload = job.payload or {}
    state = initial_state(
        payload.get("code", ""),
        payload.get("base_code") or "",
        payload.get("diff") or "",
        payload.get("mode") or "default",
    )
    started = time.perf_counter()
    queue_wait_ms = int((time.perf_counter() - job.created_monotonic) * 1000)
    await emit(
        {
            "type": "started",
            "model": OLLAMA_MODEL,
            "message": "启动智能体审查...",
            "job_id": job.id,
            "queue_wait_ms": queue_wait_ms,
        }
    )

    final_report = ""
    async for chunk in graph_app.astream(state, stream_mode="updates"):
        if isinstance(chunk, dict):
            aggregate = chunk.get("aggregate")
            if isinstance(aggregate, dict) and aggregate.get("final_report"):
                final_report = aggregate["final_report"]
        event = _to_event(chunk)
        if event is not None:
            event["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
            event["job_id"] = job.id
            await emit(event)
    return {"final_report": final_report}


def _stream_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",  # Nginx 等反代下禁用缓冲
    }


def _stream_job(
    job: Job,
    request: Request,
    *,
    cancel_on_disconnect: bool,
    last_event_id: int = 0,
) -> StreamingResponse:
    after = max(0, last_event_id)

    async def event_generator():
        # 先订阅再读历史快照：快照之后产生的事件会进入本订阅队列，不会丢
        subscriber_queue: asyncio.Queue = asyncio.Queue()
        job.subscribers.add(subscriber_queue)
        try:
            if job.history and after + 1 < job.history[0]["seq"]:
                yield _sse(
                    {
                        "type": "error",
                        "code": "event_history_expired",
                        "job_id": job.id,
                        "message": "事件历史已过期，无法恢复该任务，请重新提交",
                    }
                )
                return

            snapshot = [event for event in job.history if event.get("seq", 0) > after]
            for event in snapshot:
                yield _sse(event, event.get("seq"))
                if event.get("type") == "done":
                    return

            if job.status in ("done", "error", "cancelled"):
                return

            while True:
                try:
                    event = await asyncio.wait_for(subscriber_queue.get(), timeout=PING_INTERVAL)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": ping\n\n"
                    continue

                yield _sse(event, event.get("seq"))
                if event.get("type") == "done":
                    break
        finally:
            job.subscribers.discard(subscriber_queue)
            if cancel_on_disconnect and job.status not in ("done", "error", "cancelled"):
                # 旧接口保持“断开即取消”的兼容语义；新任务接口断开不取消，状态仍可查询。
                with suppress(Exception, asyncio.CancelledError):
                    await asyncio.wait_for(job_manager.cancel(job.id), timeout=1.5)

    return StreamingResponse(
        event_generator(), media_type="text/event-stream", headers=_stream_headers()
    )


@app.post("/api/review/stream")
async def review_code_stream(req: ReviewRequest, request: Request) -> StreamingResponse:
    """兼容旧前端的 SSE 入口；内部仍经过全局有界队列。"""
    try:
        job = await job_manager.submit(req.model_dump(), run_review_job, emit_queued=False)
    except QueueFullError as exc:
        raise _queue_full_error(exc) from exc
    return _stream_job(job, request, cancel_on_disconnect=True)


@app.post("/api/review/jobs", status_code=202)
async def create_review_job(req: ReviewRequest) -> dict[str, Any]:
    """创建任务并立即返回 job_id，不等待模型完成。"""
    try:
        job = await job_manager.submit(req.model_dump(), run_review_job, emit_queued=True)
    except QueueFullError as exc:
        raise _queue_full_error(exc) from exc
    return job_manager.snapshot(job) or {}


@app.get("/api/review/jobs/{job_id}")
async def get_review_job(job_id: str) -> dict[str, Any]:
    snapshot = job_manager.snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="job not found")
    return snapshot


@app.get("/api/review/jobs/{job_id}/events")
async def stream_review_job_events(
    job_id: str,
    request: Request,
    last_event_id: int | None = None,
) -> StreamingResponse:
    """订阅任务事件；支持 Last-Event-ID 头部或 ?last_event_id= 查询参数断线重放。"""
    job = job_manager.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")

    header_value = request.headers.get("last-event-id")
    after = 0
    if header_value is not None:
        try:
            after = max(0, int(header_value))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Last-Event-ID 必须是整数") from exc
    elif last_event_id is not None:
        after = max(0, last_event_id)

    return _stream_job(job, request, cancel_on_disconnect=False, last_event_id=after)


@app.delete("/api/review/jobs/{job_id}")
async def cancel_review_job(job_id: str) -> dict[str, Any]:
    job = await job_manager.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job_manager.snapshot(job) or {}


@app.post("/api/review")
async def review_code(req: ReviewRequest) -> dict[str, Any]:
    """非流式版本：同样走有界队列，等待任务完成后返回报告。"""
    try:
        job = await job_manager.submit(req.model_dump(), run_review_job, emit_queued=False)
    except QueueFullError as exc:
        raise _queue_full_error(exc) from exc
    await job.finished.wait()
    if job.status == "error":
        raise HTTPException(status_code=500, detail=job.error or "review job failed")
    if job.status == "cancelled":
        raise HTTPException(status_code=409, detail="review job cancelled")
    result = job.result or {}
    return {
        "model": OLLAMA_MODEL,
        "report": result.get("final_report", ""),
        "job_id": job.id,
    }


def _norm(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    info: dict[str, Any] = {
        "api": "ok",
        "model": OLLAMA_MODEL,
        "ollama": "unknown",
        "model_present": None,
        "queue": job_manager.stats(),
    }
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{OLLAMA_BASE_URL}/api/tags")
            resp.raise_for_status()
            names = [m.get("name", "") for m in resp.json().get("models", [])]
        info["ollama"] = "ok"
        info["model_present"] = _norm(OLLAMA_MODEL) in {_norm(n) for n in names}
    except Exception as exc:  # noqa: BLE001
        info["ollama"] = f"unreachable: {type(exc).__name__}"
    return info


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "service": "CodeGuardian",
        "stream": "POST /api/review/stream",
        "create_job": "POST /api/review/jobs",
        "job_status": "GET /api/review/jobs/{job_id}",
        "job_events": "GET /api/review/jobs/{job_id}/events",
        "cancel_job": "DELETE /api/review/jobs/{job_id}",
        "sync": "POST /api/review",
        "health": "GET /healthz",
        "docs": "/docs",
        "queue": job_manager.stats(),
    }
