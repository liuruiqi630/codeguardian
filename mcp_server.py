"""CodeGuardian MCP 工具服务。

同时提供：
1. 真正的 MCP 协议端点：POST/GET /mcp（Streamable HTTP，官方 mcp Python SDK）；
   MCP 工具 lint_code：Bandit + Ruff + 标准库 AST + Radon；
2. 兼容的 REST 入口：POST /tools/lint、GET /health（调试/旧客户端）。

设计要点：
1. 定位权归工具 —— 行号、规则、严重级别全部来自引擎，模型不参与；
2. 失败降级 —— 任一引擎不可用时记录状态，两个都挂才回退到内置正则；
3. 接口稳定 —— 始终返回 {"lint_issues": [...], "summary": {...},
   "tools_status": {...}, "structure": {...}}。
"""
import ast
import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

SCANNER = os.getenv("SCANNER", "engines").lower()   # engines | regex
SCAN_TIMEOUT = float(os.getenv("SCAN_TIMEOUT", "20"))

SEVERITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}

# 官方 MCP Python SDK 的 FastMCP 服务实例。
# json_response=True：Streamable HTTP 使用 application/json 返回 JSON-RPC 响应，便于调试。
mcp = FastMCP(
    "CodeGuardian",
    instructions=(
        "CodeGuardian 本地代码审查工具服务。"
        "调用 lint_code 获取 Bandit/Ruff 告警、AST 函数结构与 Radon 圈复杂度。"
    ),
    json_response=True,
)


class CodeInput(BaseModel):
    code: str = Field(..., max_length=200_000)


# --------------------------------------------------------------------------
# 引擎调用
# --------------------------------------------------------------------------
def _run(cmd: list[str], cwd: str) -> tuple[int, str, str]:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=SCAN_TIMEOUT)
    return proc.returncode, proc.stdout, proc.stderr


def _bandit_severity(raw: str | None) -> str:
    return {"HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"}.get((raw or "").upper(), "Medium")


# Ruff 不提供 severity，这里按规则给出显式映射；未列出的回退到前缀推断。
# 原则：会导致运行时错误的给 High，纯风格/冗余的给 Low。
RUFF_SEVERITY: dict[str, str] = {
    "E999": "High",    # 语法错误
    "F821": "High",    # 未定义名字，运行必崩 NameError
    "F823": "High",    # 局部变量赋值前引用
    "F811": "Medium",  # 重复定义
    "F601": "Medium",  # 字典键字面量重复
    "F632": "Medium",  # 用 is 比较字面量
    "E722": "Medium",  # 裸 except
    "C901": "Medium",  # 圈复杂度超阈值
    "B006": "Medium",  # 可变默认参数
    "F401": "Low",     # 未使用导入
    "F841": "Low",     # 未使用变量
    "F541": "Low",     # 无占位符的 f-string
    "E711": "Low",     # 与 None 用 ==
    "E712": "Low",     # 与 True/False 用 ==
    "E713": "Low",     # not in 写法
    "E714": "Low",     # not is 写法
    "E402": "Low",     # import 不在顶部
    "E501": "Low",     # 行过长
}


def _ruff_severity(rule: str) -> str:
    if rule in RUFF_SEVERITY:
        return RUFF_SEVERITY[rule]
    if rule.startswith("E9"):
        return "High"          # 其他语法/IO 错误
    if rule.startswith("S"):
        return "High"          # flake8-bandit
    if rule.startswith(("B", "C90")):
        return "Medium"        # bugbear / 复杂度
    if rule.startswith("F"):
        return "Medium"        # 其余 pyflakes
    return "Low"               # E/W 风格类


def _run_bandit(path: Path, cwd: str) -> tuple[list[dict[str, Any]], str]:
    try:
        _, out, err = _run(["bandit", "-f", "json", "-q", path.name], cwd)
    except FileNotFoundError:
        return [], "missing"
    except subprocess.TimeoutExpired:
        return [], "timeout"
    except Exception as exc:  # noqa: BLE001
        return [], f"error:{type(exc).__name__}"
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return [], f"parse_error:{(err or '').strip()[:60] or 'empty output'}"

    findings = []
    for item in data.get("results", []):
        rule = item.get("test_id") or "B000"
        line_range = item.get("line_range") or [item.get("line_number")]
        code_text = (item.get("code") or "").strip()
        findings.append(
            {
                "id": f"bandit:{rule}",
                "tool": "bandit",
                "category": "security",
                "rule": rule,
                "name": item.get("test_name"),
                "severity": _bandit_severity(item.get("issue_severity")),
                "confidence": (item.get("issue_confidence") or "").lower() or None,
                "line": item.get("line_number"),
                "end_line": line_range[-1],
                "message": item.get("issue_text"),
                "snippet": code_text.splitlines()[0][:200] if code_text else "",
                "url": item.get("more_info"),
            }
        )
    return findings, "ok"


def _run_ruff(path: Path, cwd: str) -> tuple[list[dict[str, Any]], str]:
    try:
        _, out, err = _run(["ruff", "check", "--output-format=json", "--no-cache", path.name], cwd)
    except FileNotFoundError:
        return [], "missing"
    except subprocess.TimeoutExpired:
        return [], "timeout"
    except Exception as exc:  # noqa: BLE001
        return [], f"error:{type(exc).__name__}"
    try:
        data = json.loads(out or "[]")
    except json.JSONDecodeError:
        return [], f"parse_error:{(err or '').strip()[:60] or 'empty output'}"

    findings = []
    for item in data:
        rule = item.get("code") or "RUFF"
        loc = item.get("location") or {}
        end = item.get("end_location") or loc
        findings.append(
            {
                "id": f"ruff:{rule}",
                "tool": "ruff",
                "category": "quality",
                "rule": rule,
                "name": None,
                "severity": _ruff_severity(rule),
                "confidence": None,
                "line": loc.get("row"),
                "end_line": end.get("row"),
                "message": item.get("message"),
                "snippet": "",
                "url": item.get("url"),
            }
        )
    return findings, "ok"


# --------------------------------------------------------------------------
# 正则兜底（两个引擎都不可用时启用）
# --------------------------------------------------------------------------
RULES: list[tuple[str, str, re.Pattern[str], str]] = [
    ("Critical", "hardcoded-credential",
     re.compile(r"""(?i)(password|passwd|pwd|secret|api_?key|access_?token|auth_token)\s*[:=]\s*['"][^'"]{3,}['"]"""),
     "疑似硬编码凭据，应改为环境变量或密钥管理服务读取。"),
    ("High", "eval-usage", re.compile(r"(?<![\w.])eval\s*\("),
     "eval() 会执行任意表达式，存在代码注入风险。"),
    ("High", "exec-usage", re.compile(r"(?<![\w.])exec\s*\("),
     "exec() 会执行任意代码，存在代码注入风险。"),
    ("Critical", "os-system", re.compile(r"\bos\.system\s*\("),
     "os.system() 直接拼接 shell 命令，存在命令注入风险。"),
    ("High", "subprocess-shell-true", re.compile(r"subprocess\.\w+\s*\([^)]*shell\s*=\s*True"),
     "shell=True 会让参数经过 shell 解析，存在命令注入风险。"),
    ("High", "pickle-deserialize", re.compile(r"\bpickle\.loads?\s*\("),
     "反序列化不可信数据可导致任意代码执行。"),
    ("Medium", "yaml-unsafe-load", re.compile(r"\byaml\.load\s*\("),
     "yaml.load() 未指定 SafeLoader，可能触发任意对象构造。"),
    ("Medium", "sql-string-build", re.compile(r"""\bexecute\s*\(\s*(?:f['"]|[^)]*\+)"""),
     "SQL 由字符串拼接构造，存在注入风险，应使用参数化查询。"),
    ("High", "sql-string-concat", re.compile(r"""(?i)\b(?:select|insert|update|delete)\b[^;\n]*['"]\s*\+"""),
     "SQL 关键字后出现字符串与变量用 + 拼接，存在注入风险，应使用参数化查询。"),
    ("Medium", "tls-verify-disabled", re.compile(r"verify\s*=\s*False"),
     "关闭了 TLS 证书校验，存在中间人攻击风险。"),
    ("Low", "debug-enabled", re.compile(r"(?i)\bdebug\s*=\s*True"),
     "生产环境不应开启 debug，可能泄露堆栈与内部信息。"),
    ("Low", "bare-except", re.compile(r"^\s*except\s*:"),
     "裸 except 会吞掉所有异常（含 KeyboardInterrupt），建议捕获具体类型。"),
]


def _scan_regex(code: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for lineno, line in enumerate(code.splitlines(), start=1):
        for severity, rule, pattern, message in RULES:
            if not pattern.search(line):
                continue
            if rule == "yaml-unsafe-load" and ("SafeLoader" in line or "safe_load" in line):
                continue
            if (rule, lineno) in seen:
                continue
            seen.add((rule, lineno))
            findings.append(
                {
                    "id": f"regex:{rule}",
                    "tool": "regex",
                    "category": "security" if severity in ("Critical", "High") else "quality",
                    "rule": rule,
                    "name": None,
                    "severity": severity,
                    "confidence": None,
                    "line": lineno,
                    "end_line": lineno,
                    "message": message,
                    "snippet": line.strip()[:160],
                    "url": None,
                }
            )
    return findings


# --------------------------------------------------------------------------
# 归一化与聚合
# --------------------------------------------------------------------------
def _dedup(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, Any]] = set()
    result = []
    for item in findings:
        key = (item["tool"], item["rule"], item["line"])
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    result.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["line"] or 0))
    return result


def _summary(findings: list[dict[str, Any]]) -> dict[str, int]:
    counts = {level: 0 for level in SEVERITY_ORDER}
    for item in findings:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1
    return {"total": len(findings), **counts}


# --------------------------------------------------------------------------
# 结构与复杂度（AST + Radon）
# --------------------------------------------------------------------------
def _analyze_code(code: str) -> tuple[dict[str, Any], dict[str, str]]:
    """用标准库 ast 提取函数结构，用 radon 计算圈复杂度。

    返回 (structure, status)，status 用于 tools_status 中的 ast / radon 状态。
    """
    code = code.lstrip("\ufeff")  # 去掉 BOM，否则 ast.parse 直接报错
    lines = code.splitlines()
    status = {"ast": "ok", "radon": "ok"}
    result: dict[str, Any] = {
        "functions": [],
        "metrics": {
            "total_loc": len(lines),
            "function_count": 0,
            "max_complexity": 0,
            "avg_complexity": 0.0,
        },
    }
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        result["metrics"]["syntax_error"] = f"{exc.msg} (line {exc.lineno})"
        status["ast"] = "syntax_error"
        status["radon"] = "skipped"
        return result, status

    # 只收集顶层函数和方法：嵌套函数 Radon 不返回复杂度，列出来只会显示错误的 1
    funcs: list[dict[str, Any]] = []

    def _collect(node: ast.AST, depth: int) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if depth == 0:
                    end = getattr(child, "end_lineno", child.lineno)
                    args = [a.arg for a in child.args.args]
                    args += [a.arg for a in child.args.kwonlyargs]
                    if child.args.vararg:
                        args.append("*" + child.args.vararg.arg)
                    if child.args.kwarg:
                        args.append("**" + child.args.kwarg.arg)
                    funcs.append(
                        {
                            "name": child.name,
                            "start_line": child.lineno,
                            "end_line": end,
                            "args": args,
                            "loc": end - child.lineno + 1,
                            "complexity": 1,
                        }
                    )
                _collect(child, depth + 1)
            else:
                _collect(child, depth)

    _collect(tree, 0)

    # 用同一棵 AST 算复杂度，按 (函数名, 起始行) 精确匹配，避免同名函数互相覆盖
    try:
        from radon.complexity import cc_visit_ast

        cmap = {(block.name, block.lineno): block.complexity for block in cc_visit_ast(tree)}
        for func in funcs:
            func["complexity"] = cmap.get((func["name"], func["start_line"]), 1)
    except Exception as exc:  # noqa: BLE001 - 复杂度是增强信息，失败不影响主流程
        status["radon"] = f"error:{type(exc).__name__}"

    if funcs:
        complexities = [f["complexity"] for f in funcs]
        result["metrics"]["max_complexity"] = max(complexities)
        result["metrics"]["avg_complexity"] = round(sum(complexities) / len(complexities), 1)
    result["functions"] = funcs
    result["metrics"]["function_count"] = len(funcs)
    return result, status


def _lint_code_impl(code: str) -> dict[str, Any]:
    """静态扫描 + 结构分析的实现；REST 与 MCP 工具共用。"""
    normalized = code.lstrip("\ufeff")
    structure, structure_status = _analyze_code(normalized)

    if SCANNER == "regex":
        findings = _dedup(_scan_regex(normalized))
        return {
            "lint_issues": findings,
            "summary": _summary(findings),
            "tools_status": {"mode": "regex", "regex": "ok", **structure_status},
            "structure": structure,
        }

    workdir = tempfile.mkdtemp(prefix="cg-scan-")
    try:
        path = Path(workdir) / "input.py"
        path.write_text(normalized, encoding="utf-8")
        bandit_findings, bandit_status = _run_bandit(path, workdir)
        ruff_findings, ruff_status = _run_ruff(path, workdir)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    status = {
        "mode": "engines",
        "bandit": bandit_status,
        "ruff": ruff_status,
        **structure_status,
    }
    findings = _dedup(bandit_findings + ruff_findings)

    # 两个引擎都没跑成才回退正则；引擎正常但零命中属于正常结果
    if bandit_status != "ok" and ruff_status != "ok":
        findings = _dedup(_scan_regex(normalized))
        status["regex"] = "fallback"

    return {
        "lint_issues": findings,
        "summary": _summary(findings),
        "tools_status": status,
        "structure": structure,
    }


@mcp.tool()
async def lint_code(code: str) -> dict[str, Any]:
    """对 Python 源码运行 Bandit、Ruff、AST 和 Radon，返回安全/质量命中和函数结构指标。"""
    # 同步子进程放到线程里执行，避免阻塞 MCP 服务的事件循环。
    return await asyncio.to_thread(_lint_code_impl, code)


# 必须先调用 streamable_http_app() 创建 session_manager，FastAPI lifespan 才能启动它。
mcp_http_app = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 把 MCP 的 Streamable HTTP 会话管理器挂到宿主 FastAPI 的生命周期中。
    # 注意：Mount 的子应用自己的 lifespan 不会自动执行。
    async with mcp.session_manager.run():
        yield


mcp_app = FastAPI(
    title="CodeGuardian MCP Server",
    version="2.1.0",
    lifespan=lifespan,
)


@mcp_app.post("/tools/lint")
def run_linter(data: CodeInput) -> dict[str, Any]:
    """兼容 REST 入口：与 MCP 工具 lint_code 共用同一实现。"""
    return _lint_code_impl(data.code)


@mcp_app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "mcp-server",
        "scanner": SCANNER,
        "mcp_endpoint": "/mcp",
        "protocol": "streamable-http",
    }


# 放在所有普通 HTTP 路由之后。挂载的 MCP 子应用内部路由为 /mcp。
mcp_app.mount("/", mcp_http_app)
