"""工具层召回率评测。

指标定义：
- recall：样本期望的规则中，有多少被 Bandit / Ruff 命中（定位是否可靠）；
- tools_ok：本次运行工具是否正常（引擎挂了召回率没有意义）。

默认只测工具层（通过真正的 MCP 客户端调用 lint_code，秒级）；
加 `--llm` 会走新的任务化 API 跑完整链路，统计模型 JSON 合法率与校验拦截率。

用法：
    docker compose run --rm --no-deps -v "${PWD}:/app" api python evaluation/run_eval.py
    docker compose run --rm --no-deps -v "${PWD}:/app" api python evaluation/run_eval.py --llm 3

前置条件：mcp-server 已启动并 healthy（docker compose up -d）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))  # 允许从 evaluation/ 目录直接运行

from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamablehttp_client  # noqa: E402

MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:8001/mcp")
MCP_TIMEOUT = float(os.getenv("MCP_TIMEOUT", "30"))


def load_samples() -> list[dict]:
    return json.loads((ROOT / "samples.json").read_text(encoding="utf-8"))


def _tool_payload(result) -> dict:
    payload = result.structuredContent
    if isinstance(payload, dict):
        return payload
    for item in getattr(result, "content", None) or []:
        if getattr(item, "type", None) == "text":
            try:
                parsed = json.loads(item.text)
            except (TypeError, ValueError):
                continue
            if isinstance(parsed, dict):
                return parsed
    raise RuntimeError("MCP lint_code 返回值不是 JSON 对象")


async def _mcp_lint_many(samples: list[dict]) -> list[dict]:
    """复用一个 MCP 会话，依次调用 lint_code。"""
    results: list[dict] = []
    async with streamablehttp_client(
        MCP_SERVER_URL,
        timeout=MCP_TIMEOUT,
        sse_read_timeout=max(MCP_TIMEOUT, 60.0),
    ) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            for sample in samples:
                result = await session.call_tool("lint_code", {"code": sample["code"]})
                if getattr(result, "isError", False):
                    raise RuntimeError(f"MCP lint_code 调用失败: {sample.get('name', '')}")
                results.append(_tool_payload(result))
    return results


def evaluate_tools(samples: list[dict]) -> int:
    try:
        bodies = asyncio.run(_mcp_lint_many(samples))
    except Exception as exc:  # noqa: BLE001
        print(
            f"无法调用 MCP 工具服务 {MCP_SERVER_URL}: {type(exc).__name__}: {exc}\n"
            "请确认 mcp-server 已启动：docker compose up -d"
        )
        return 2

    hits = 0
    print(f"{'样本':<24}{'期望':<12}{'命中规则':<40}{'结果'}")
    print("-" * 92)
    for sample, body in zip(samples, bodies):
        rules = {item["rule"] for item in body.get("lint_issues", [])}
        hit = any(rule in rules for rule in sample["expect"])
        hits += 1 if hit else 0
        shown = ",".join(sorted(rules))[:38] or "-"
        print(f"{sample['name']:<24}{','.join(sample['expect']):<12}{shown:<40}{'OK' if hit else 'MISS'}")
    total = len(samples)
    print("-" * 92)
    print(f"工具层召回率: {hits}/{total} = {hits / total:.0%}")
    return 0 if hits == total else 1


def evaluate_llm(samples: list[dict], limit: int) -> None:
    from fastapi.testclient import TestClient

    from main import app

    ok_json = 0
    blocked = 0
    with TestClient(app) as api:
        for sample in samples[:limit]:
            resp = api.post("/api/review/jobs", json={"code": sample["code"]})
            if resp.status_code != 202:
                print(f"[{sample['name']}] 任务创建失败: {resp.status_code}")
                continue
            job_id = resp.json()["job_id"]
            report = ""
            with api.stream("GET", f"/api/review/jobs/{job_id}/events") as stream:
                for line in stream.iter_lines():
                    if not line.startswith("data: "):
                        continue
                    event = json.loads(line[6:])
                    if event.get("type") == "report":
                        report = event.get("content", "")
            if "模型审查失败" in report or "不是合法 JSON" in report:
                print(f"[{sample['name']}] JSON 失败")
                continue
            ok_json += 1
            if "校验丢弃" in report and "校验丢弃 0" not in report:
                blocked += 1
            print(f"[{sample['name']}] 完成")
    print(f"\n模型 JSON 成功率: {ok_json}/{limit}")
    print(f"触发校验拦截的样本: {blocked}/{limit}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", type=int, default=0, help="额外跑 N 条完整链路")
    args = parser.parse_args()

    samples = load_samples()
    code = evaluate_tools(samples)
    if args.llm:
        print()
        evaluate_llm(samples, args.llm)
    return code


if __name__ == "__main__":
    sys.exit(main())
