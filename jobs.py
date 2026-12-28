"""有界任务调度器。

提供三件事：
1. 全局 FIFO 等待队列（有界）——队列满时由调用方返回 429；
2. 固定并发上限——用 asyncio.Semaphore 控制同时执行的审查任务；
3. 任务生命周期管理——状态、取消、TTL 清理、事件流。
"""
from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

Emit = Callable[[dict[str, Any]], Awaitable[None]]
Runner = Callable[["Job", Emit], Awaitable[Any]]

TERMINAL_STATUSES = {"done", "error", "cancelled"}


class QueueFullError(RuntimeError):
    """等待队列已满。"""

    def __init__(self, queue_size: int, retry_after: int) -> None:
        super().__init__(f"review queue is full (waiting={queue_size})")
        self.queue_size = queue_size
        self.retry_after = retry_after


@dataclass
class Job:
    id: str
    payload: Any
    runner: Runner = field(repr=False)
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    created_monotonic: float = field(default_factory=time.perf_counter)
    started_at: float | None = None
    finished_at: float | None = None
    started_monotonic: float | None = None
    error: str | None = None
    result: Any = None
    # P2：事件序号 + 环形历史 + 多订阅者队列；支持 Last-Event-ID 重放
    history: deque = field(default_factory=deque, repr=False)
    subscribers: set[asyncio.Queue] = field(default_factory=set, repr=False)
    next_seq: int = 0
    finished: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    task: asyncio.Task | None = field(default=None, repr=False)

    def publish(self, event: dict[str, Any]) -> dict[str, Any]:
        """给事件分配递增序号，写入历史并广播给所有 SSE 订阅者。"""
        self.next_seq += 1
        payload = {**event, "seq": self.next_seq}
        self.history.append(payload)
        for queue in list(self.subscribers):
            queue.put_nowait(payload)
        return payload


class JobManager:
    def __init__(
        self,
        *,
        max_active: int = 1,
        max_queue_size: int = 10,
        retry_after: int = 5,
        job_ttl: float = 600.0,
        cleanup_interval: float = 30.0,
        event_history_size: int = 200,
    ) -> None:
        self.max_active = max(1, max_active)
        self.max_queue_size = max(1, max_queue_size)
        self.retry_after = max(1, retry_after)
        self.job_ttl = max(1.0, job_ttl)
        self.cleanup_interval = max(1.0, cleanup_interval)
        self.event_history_size = max(10, event_history_size)

        self._jobs: dict[str, Job] = {}
        self._waiting: deque[str] = deque()
        self._cond = asyncio.Condition()
        self._slots = asyncio.Semaphore(self.max_active)
        self._dispatcher: asyncio.Task | None = None
        self._cleanup_task: asyncio.Task | None = None
        self._closed = False
        self._active = 0

    # ------------------------------------------------------------------ 生命周期
    async def start(self) -> None:
        """懒启动调度循环（必须在运行中的事件循环里调用）。"""
        if self._closed:
            raise RuntimeError("job manager is closed")
        if self._dispatcher is None or self._dispatcher.done():
            self._dispatcher = asyncio.create_task(
                self._dispatch_loop(), name="codeguardian-dispatcher"
            )
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(
                self._cleanup_loop(), name="codeguardian-job-cleanup"
            )

    async def close(self) -> None:
        self._closed = True
        async with self._cond:
            self._cond.notify_all()
        if self._dispatcher and not self._dispatcher.done():
            self._dispatcher.cancel()
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
        running = [job.task for job in self._jobs.values() if job.task and not job.task.done()]
        for task in running:
            task.cancel()
        if self._dispatcher:
            with suppress(asyncio.CancelledError):
                await self._dispatcher
        if self._cleanup_task:
            with suppress(asyncio.CancelledError):
                await self._cleanup_task
        if running:
            await asyncio.gather(*running, return_exceptions=True)

    # ------------------------------------------------------------------ 提交 / 查询
    async def submit(
        self,
        payload: Any,
        runner: Runner,
        *,
        emit_queued: bool = False,
    ) -> Job:
        await self.start()
        async with self._cond:
            if self._closed:
                raise RuntimeError("job manager is closed")
            if len(self._waiting) >= self.max_queue_size:
                raise QueueFullError(len(self._waiting), self.retry_after)
            job = Job(
                id=uuid.uuid4().hex,
                payload=payload,
                runner=runner,
                history=deque(maxlen=self.event_history_size),
            )
            self._jobs[job.id] = job
            self._waiting.append(job.id)
            position = len(self._waiting)
            if emit_queued:
                job.publish(
                    {
                        "type": "queued",
                        "job_id": job.id,
                        "job_status": "queued",
                        "queue_position": position,
                        "message": "已进入审查队列",
                    }
                )
            self._cond.notify()
        return job

    def get_job(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def queue_position(self, job_id: str) -> int | None:
        try:
            return self._waiting.index(job_id) + 1
        except ValueError:
            return None

    def snapshot(self, job_or_id: Job | str) -> dict[str, Any] | None:
        job = self._jobs.get(job_or_id) if isinstance(job_or_id, str) else job_or_id
        if job is None:
            return None
        elapsed_ms: int | None = None
        if job.started_monotonic is not None:
            elapsed_ms = int((time.perf_counter() - job.started_monotonic) * 1000)
        return {
            "job_id": job.id,
            "status": job.status,
            "queue_position": self.queue_position(job.id) if job.status == "queued" else None,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "elapsed_ms": elapsed_ms,
            "error": job.error,
            "last_seq": job.next_seq,
        }

    def stats(self) -> dict[str, int]:
        return {
            "active": self._active,
            "queue_depth": len(self._waiting),
            "max_active": self.max_active,
            "max_queue_size": self.max_queue_size,
            "total_jobs": len(self._jobs),
        }

    # ------------------------------------------------------------------ 取消
    async def cancel(self, job_id: str) -> Job | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if job.status in TERMINAL_STATUSES:
            return job

        removed = False
        async with self._cond:
            if job_id in self._waiting:
                self._waiting.remove(job_id)
                removed = True
                self._notify_queue_positions()

        if removed:
            job.status = "cancelled"
            job.finished_at = time.time()
            job.publish({"type": "cancelled", "job_id": job.id, "message": "任务已取消"})
            job.publish(
                {"type": "done", "job_id": job.id, "status": "cancelled", "elapsed_ms": 0}
            )
            job.finished.set()
            return job

        if job.task and not job.task.done():
            job.task.cancel()
            # 给取消一个短暂的收敛时间；模型请求可能仍在收尾，不无限等待
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(job.finished.wait(), timeout=1.0)
        return job

    def _notify_queue_positions(self) -> None:
        """等待队列变化后，向仍在排队的任务推送新的队列位置。"""
        for index, job_id in enumerate(self._waiting, start=1):
            job = self._jobs.get(job_id)
            if job is not None and job.status == "queued":
                job.publish(
                    {
                        "type": "queued",
                        "job_id": job_id,
                        "job_status": "queued",
                        "queue_position": index,
                        "message": "排队位置已更新",
                    }
                )

    # ------------------------------------------------------------------ 内部循环
    async def _next_job_id(self) -> str | None:
        async with self._cond:
            while not self._waiting and not self._closed:
                await self._cond.wait()
            if not self._waiting:
                return None
            job_id = self._waiting.popleft()
            self._notify_queue_positions()
            return job_id

    async def _dispatch_loop(self) -> None:
        while True:
            await self._slots.acquire()
            try:
                job_id = await self._next_job_id()
            except asyncio.CancelledError:
                self._slots.release()
                raise
            if job_id is None:
                self._slots.release()
                break
            job = self._jobs.get(job_id)
            if job is None or job.status != "queued":
                self._slots.release()
                continue
            job.task = asyncio.create_task(
                self._run_job(job), name=f"codeguardian-review-{job.id[:8]}"
            )

    async def _run_job(self, job: Job) -> None:
        job.status = "running"
        job.started_at = time.time()
        job.started_monotonic = time.perf_counter()
        self._active += 1

        async def emit(event: dict[str, Any]) -> None:
            job.publish(event)

        try:
            try:
                result = await job.runner(job, emit)
                job.result = result
                if job.status != "cancelled":
                    job.status = "done"
            except asyncio.CancelledError:
                job.status = "cancelled"
                job.publish({"type": "cancelled", "job_id": job.id, "message": "任务已取消"})
            except Exception as exc:  # noqa: BLE001 - 状态机边界需要记录所有异常
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"
                job.publish({"type": "error", "job_id": job.id, "message": job.error})
        finally:
            job.finished_at = time.time()
            elapsed_ms = int(
                (time.perf_counter() - (job.started_monotonic or job.created_monotonic)) * 1000
            )
            job.publish(
                {
                    "type": "done",
                    "job_id": job.id,
                    "status": job.status,
                    "elapsed_ms": elapsed_ms,
                }
            )
            job.finished.set()
            self._active -= 1
            self._slots.release()

    async def _cleanup_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(self.cleanup_interval)
            now = time.time()
            stale = [
                job_id
                for job_id, job in self._jobs.items()
                if job.status in TERMINAL_STATUSES
                and job.finished_at is not None
                and now - job.finished_at >= self.job_ttl
            ]
            for job_id in stale:
                self._jobs.pop(job_id, None)
