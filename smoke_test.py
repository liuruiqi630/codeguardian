"""端到端冒烟测试（v2：真实引擎 + 证据校验）。

覆盖：
1. MCP 层：Bandit / Ruff 是否接管定位，工具状态是否上报；真实 MCP 协议（initialize / tools/list / tools/call）；
2. 正则兜底：引擎不可用时仍能出结果；
3. 校验器：ref 容错、行号越界、证据不匹配是否被正确丢弃；
4. 任务化 API：创建 job、SSE 事件序号与报告四段式结构；
5. 输入校验与旧接口清理（旧路由返回 404）。

用法（容器内，无需本地 Python 环境）：
    docker compose run --rm --no-deps -v "${PWD}:/app" api python smoke_test.py
"""
from __future__ import annotations

import asyncio
import json
import os

from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from agents import _validate
from jobs import JobManager, QueueFullError
from mcp_server import _scan_regex

SAMPLE = '''import subprocess

def login(user, password):
    pwd = '123456'
    query = "SELECT * FROM users WHERE name='" + user + "'"
    cursor.execute(query)
    eval(user)
    subprocess.run("echo " + user, shell=True)
'''

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok:
        failures.append(name)


MCP_URL = os.getenv("MCP_SERVER_URL", "http://localhost:8001/mcp")


def _extract_payload(result) -> dict:
    payload = result.structuredContent
    if isinstance(payload, dict):
        return payload
    for item in result.content:
        if getattr(item, "type", None) == "text":
            try:
                parsed = json.loads(item.text)
            except (TypeError, ValueError):
                continue
            if isinstance(parsed, dict):
                return parsed
    raise RuntimeError("MCP lint_code 返回不是结构化对象")


async def _mcp_protocol_case() -> dict:
    async with streamablehttp_client(MCP_URL, timeout=30, sse_read_timeout=60) as (
        read_stream,
        write_stream,
        _,
    ):
        async with ClientSession(read_stream, write_stream) as session:
            init_result = await session.initialize()
            tools_result = await session.list_tools()
            tool_names = [tool.name for tool in tools_result.tools]
            lint_tool = next((t for t in tools_result.tools if t.name == "lint_code"), None)
            result = await session.call_tool("lint_code", {"code": SAMPLE})
            return {
                "server_name": getattr(getattr(init_result, "serverInfo", None), "name", ""),
                "protocol": getattr(init_result, "protocolVersion", ""),
                "tools": tool_names,
                "required": getattr(lint_tool, "inputSchema", {}).get("required", []),
                "is_error": bool(getattr(result, "isError", False)),
                "payload": _extract_payload(result),
            }


async def _mcp_lint(code: str) -> dict:
    async with streamablehttp_client(MCP_URL, timeout=30, sse_read_timeout=60) as (
        read_stream,
        write_stream,
        _,
    ):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool("lint_code", {"code": code})
            if getattr(result, "isError", False):
                raise RuntimeError("MCP lint_code 调用失败")
            return _extract_payload(result)


print("== 1. 真正 MCP 协议（initialize / tools/list / tools/call） ==")
mcp_proto = asyncio.run(_mcp_protocol_case())
check("MCP initialize 返回 serverInfo", bool(mcp_proto["server_name"]), str(mcp_proto["server_name"]))
check("MCP initialize 协商 protocolVersion", bool(mcp_proto["protocol"]), str(mcp_proto["protocol"]))
check("MCP tools/list 包含 lint_code", "lint_code" in mcp_proto["tools"], str(mcp_proto["tools"]))
check("MCP lint_code inputSchema 需要 code", "code" in mcp_proto["required"], str(mcp_proto["required"]))
proto_payload = mcp_proto["payload"] if isinstance(mcp_proto["payload"], dict) else {}
proto_rules = {item.get("rule") for item in proto_payload.get("lint_issues", [])}
check(
    "MCP tools/call 返回结构化扫描结果",
    not mcp_proto["is_error"] and bool(proto_payload.get("structure", {}).get("functions")),
    str(list(proto_payload)[:5]),
)
check("MCP tools/call 命中 B608", "B608" in proto_rules, str(sorted(proto_rules)))

print("\n== 1b. 静态引擎与结构（通过 MCP lint_code） ==")
body = proto_payload
status = body.get("tools_status", {})
check("bandit 正常", status.get("bandit") == "ok", json.dumps(status, ensure_ascii=False))
check("ruff 正常", status.get("ruff") == "ok", json.dumps(status, ensure_ascii=False))
rules = {item["rule"] for item in body.get("lint_issues", [])}
check("命中 SQL 注入 B608", "B608" in rules, str(sorted(rules)))
check("命中 eval B307", "B307" in rules, str(sorted(rules)))
check("命中 shell=True B602", "B602" in rules, str(sorted(rules)))
check("命中硬编码密码 B105", "B105" in rules, str(sorted(rules)))
check("命中未定义名 F821", "F821" in rules, str(sorted(rules)))

structure = body.get("structure", {})
check("ast 正常", status.get("ast") == "ok", json.dumps(status, ensure_ascii=False))
check("radon 正常", status.get("radon") == "ok", json.dumps(status, ensure_ascii=False))
check("结构包含函数 login", any(f.get("name") == "login" for f in structure.get("functions", [])))
check(
    "结构指标含复杂度",
    structure.get("metrics", {}).get("function_count", 0) == 1
    and structure.get("metrics", {}).get("max_complexity", 0) >= 1,
    str(structure.get("metrics")),
)

dup_code = """class A:
    def f(self):
        if x:
            return 1
        return 0

class B:
    def f(self):
        for i in range(3):
            if i:
                return 1
        return 0
"""
dup_structure = asyncio.run(_mcp_lint(dup_code)).get("structure", {})
dup_complexities = sorted(
    f.get("complexity") for f in dup_structure.get("functions", []) if f.get("name") == "f"
)
check("同名方法复杂度独立", dup_complexities == [2, 3], str(dup_complexities))

nested_code = """def outer(a, *args, **kwargs):
    def inner():
        if a:
            return 1
        return 0
    return inner
"""
nested_structure = asyncio.run(_mcp_lint(nested_code)).get("structure", {})
nested_names = [f.get("name") for f in nested_structure.get("functions", [])]
check("只收集顶层函数（跳过嵌套）", nested_names == ["outer"], str(nested_names))
check(
    "参数含 *args/**kwargs",
    nested_structure.get("functions", [{}])[0].get("args") == ["a", "*args", "**kwargs"],
    str(nested_structure.get("functions", [{}])[0].get("args")),
)

print("\n== 2. 正则兜底 ==")
fallback_rules = {item["rule"] for item in _scan_regex(SAMPLE)}
check("兜底命中 eval-usage", "eval-usage" in fallback_rules, str(sorted(fallback_rules)))

print("\n== 3. 输出校验器 ==")
findings = [
    {
        "id": "bandit:B608",
        "rule": "B608",
        "line": 6,
        "severity": "Medium",
        "tool": "bandit",
        "category": "security",
        "message": "SQL",
    }
]
good = {
    "findings": [{"ref": "B608", "verdict": "confirmed", "explanation": "x", "fix": "y"}],
    "extra": [{"line": 6, "issue": "x", "evidence": "cursor.execute(query)", "confidence": "low"}],
}
confirmed, extras, dropped = _validate(good, findings, SAMPLE)
check("裸规则名可解析", len(confirmed) == 1, str(confirmed))
check("证据匹配通过", len(extras) == 1, str(extras))
check("无误杀", len(dropped) == 0, str(dropped))

bad = {
    "findings": [{"ref": "bandit:X999"}],
    "extra": [
        {"line": 999, "issue": "越界", "evidence": "x"},
        {"line": 6, "issue": "编造证据", "evidence": "完全不存在的代码片段abc"},
    ],
}
confirmed2, extras2, dropped2 = _validate(bad, findings, SAMPLE)
reasons = {d.get("reason") for d in dropped2}
check("未知 ref 被丢弃", "unknown_ref" in reasons, str(reasons))
check("越界行号被丢弃", "bad_line" in reasons, str(reasons))
check("编造证据被丢弃", "evidence_mismatch" in reasons, str(reasons))
check("坏输入零放行", not confirmed2 and not extras2)

print("\n== 4. 有界任务队列 ==")


async def _queue_case() -> dict:
    active = 0
    max_seen = 0
    first_started = asyncio.Event()
    release_first = asyncio.Event()

    async def fake_runner(job, emit):
        nonlocal active, max_seen
        active += 1
        max_seen = max(max_seen, active)
        await emit({"type": "started", "job_id": job.id})
        if job.payload.get("n") == 1:
            first_started.set()
            await release_first.wait()
        await asyncio.sleep(0.02)
        active -= 1
        return {"ok": True}

    mgr = JobManager(max_active=1, max_queue_size=2, retry_after=7, job_ttl=60.0)
    await mgr.start()
    try:
        j1 = await mgr.submit({"n": 1}, fake_runner)
        await asyncio.wait_for(first_started.wait(), timeout=2)
        subscriber = asyncio.Queue()
        j1.subscribers.add(subscriber)
        j2 = await mgr.submit({"n": 2}, fake_runner)
        j3 = await mgr.submit({"n": 3}, fake_runner)
        p2 = mgr.snapshot(j2)["queue_position"]
        p3 = mgr.snapshot(j3)["queue_position"]

        full_exc = None
        try:
            await mgr.submit({"n": 4}, fake_runner)
        except QueueFullError as exc:
            full_exc = exc

        await mgr.cancel(j2.id)
        cancelled_status = mgr.snapshot(j2)["status"]
        p3_after = mgr.snapshot(j3)["queue_position"]

        release_first.set()
        await asyncio.wait_for(
            asyncio.gather(j1.finished.wait(), j3.finished.wait()), timeout=3
        )
        stats = mgr.stats()
        received = []
        while not subscriber.empty():
            received.append(subscriber.get_nowait())
        j3_queue_positions = [
            event.get("queue_position")
            for event in j3.history
            if event.get("type") == "queued"
        ]
        return {
            "positions": (p2, p3, p3_after),
            "full": full_exc is not None and full_exc.retry_after == 7,
            "cancelled": cancelled_status == "cancelled",
            "max_concurrency": max_seen,
            "statuses": (j1.status, j3.status),
            "queue_depth_after": stats["queue_depth"],
            "sequences": [event.get("seq") for event in j1.history],
            "subscriber_done": any(event.get("type") == "done" for event in received),
            "j3_queue_positions": j3_queue_positions,
        }
    finally:
        release_first.set()
        await mgr.close()


q = asyncio.run(_queue_case())
check("队列位置 1/2", q["positions"][:2] == (1, 2), str(q["positions"]))
check("队列满抛出 QueueFullError(Retry-After=7)", q["full"])
check("取消排队任务成功", q["cancelled"])
check("取消后队列前移", q["positions"][2] == 1, str(q["positions"]))
check("并发执行数受 max_active 限制", q["max_concurrency"] == 1, str(q["max_concurrency"]))
check("任务最终完成", q["statuses"] == ("done", "done"), str(q["statuses"]))
check("队列已清空", q["queue_depth_after"] == 0, str(q["queue_depth_after"]))
check(
    "事件序号连续递增",
    q["sequences"] == list(range(1, len(q["sequences"]) + 1)) and len(q["sequences"]) >= 2,
    str(q["sequences"]),
)
check("事件发布广播给订阅者", q["subscriber_done"])
check(
    "队列位置变化推送给等待任务",
    q["j3_queue_positions"] == [1],
    str(q["j3_queue_positions"]),
)

print("\n== 5. 任务化 SSE 与报告结构 ==")
from main import app  # noqa: E402  （导入即构建客户端，不建立连接）
from mcp_server import mcp_app  # noqa: E402

with TestClient(app) as api:
    create_resp = api.post("/api/review/jobs", json={"code": SAMPLE})
    check("创建任务 202", create_resp.status_code == 202, str(create_resp.status_code))
    snapshot = create_resp.json()
    job_id = snapshot.get("job_id", "")
    check("返回 job_id", bool(job_id), str(snapshot))

    events: list[dict] = []
    with api.stream("GET", f"/api/review/jobs/{job_id}/events") as stream:
        check("SSE 200", stream.status_code == 200, str(stream.status_code))
        for line in stream.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))

    types = [e.get("type") for e in events]
    check("包含 queued", bool(types) and types[0] == "queued", str(types[:4]))
    check("包含 started", "started" in types)
    check("包含 report", "report" in types)
    check("包含 done", bool(types) and types[-1] == "done")
    check(
        "任务事件序号连续",
        [e.get("seq") for e in events] == list(range(1, len(events) + 1)),
        str([e.get("seq") for e in events]),
    )

    report = next((e["content"] for e in events if e.get("type") == "report"), "")
    for section in ("一、确定性事实", "二、模型解释", "三、模型推测", "四、运行统计"):
        check(f"报告含「{section}」", section in report)
    check("报告含扫描模式", "扫描模式" in report)
    check("报告含结构指标", "结构指标" in report)
    check("报告含校验统计", "校验丢弃" in report)

    print("\n== 6. 输入校验与旧接口清理 ==")
    check("空代码被拒绝", api.post("/api/review/jobs", json={"code": ""}).status_code == 422)
    check(
        "超长代码被拒绝",
        api.post("/api/review/jobs", json={"code": "x" * 20001}).status_code == 422,
    )
    check(
        "非法 mode 被拒绝",
        api.post("/api/review/jobs", json={"code": "x=1", "mode": "hack"}).status_code == 422,
    )
    check(
        "旧流式接口已移除",
        api.post("/api/review/stream", json={"code": SAMPLE}).status_code == 404,
    )
    check(
        "旧非流式接口已移除",
        api.post("/api/review", json={"code": SAMPLE}).status_code == 404,
    )
    check(
        "MCP 兼容 REST 已移除",
        TestClient(mcp_app).post("/tools/lint", json={"code": "x=1"}).status_code == 404,
    )

print("\n" + ("全部通过 ✅" if not failures else f"失败 {len(failures)} 项: {failures}"))
raise SystemExit(1 if failures else 0)
