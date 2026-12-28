"""工具层召回率评测。

指标定义：
- recall：样本期望的规则中，有多少被 Bandit / Ruff 命中（定位是否可靠）；
- tools_ok：本次运行工具是否正常（引擎挂了召回率没有意义）。

默认只测工具层（快，秒级）；加 `--llm` 会额外跑完整链路，统计模型 JSON 合法率与校验拦截率。

用法：
    docker compose run --rm --no-deps -v "${PWD}:/app" api python evaluation/run_eval.py
    docker compose run --rm --no-deps -v "${PWD}:/app" api python evaluation/run_eval.py --llm 3
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))  # 允许从 evaluation/ 目录直接运行

from fastapi.testclient import TestClient  # noqa: E402

from mcp_server import mcp_app  # noqa: E402
client = TestClient(mcp_app)


def load_samples() -> list[dict]:
    return json.loads((ROOT / "samples.json").read_text(encoding="utf-8"))


def evaluate_tools(samples: list[dict]) -> int:
    hits = 0
    print(f"{'样本':<24}{'期望':<12}{'命中规则':<40}{'结果'}")
    print("-" * 92)
    for sample in samples:
        resp = client.post("/tools/lint", json={"code": sample["code"]})
        body = resp.json()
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
    from main import app

    api = TestClient(app)
    ok_json = 0
    blocked = 0
    for sample in samples[:limit]:
        resp = api.post("/api/review", json={"code": sample["code"]})
        report = resp.json().get("report", "")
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
