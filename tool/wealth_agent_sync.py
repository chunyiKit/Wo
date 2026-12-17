#!/usr/bin/env python3
"""Mac-side Antigravity sync CLI for the Wo 家庭理财 (wealth) plugin.

Zero third-party dependencies (Python 3.12 standard library only).
Allows Antigravity (Gemini 4 Neon) running on the user's Mac — either on demand
or via `/schedule` — to:
  1. `pull-snapshot`: fetch the family's sanitized portfolio & valuation snapshot
     from the mainland China backend.
  2. `push-metrics`: optionally patch 10-year PE/PB/ERP percentiles into the
     backend watchlist.
  3. `push-briefing`: upload the structured macro/news AI briefing to the
     backend database and trigger the phone's JPush notification.
  4. `record-trade`: atomically apply a buy/dca/sell trade reported via chat
     into holdings AND write a linked decision log entry.
  5. `push-fundamentals`: batch-update per-holding fundamental status/notes
     and take-profit / stop-loss thresholds.
  6. `fix-holdings`: apply targeted data-hygiene corrections to holdings.

Environment variables (can be overridden via CLI flags):
  WO_WEALTH_BASE_URL     e.g. https://wo.example.com
  WO_WEALTH_FAMILY_ID    UUID of the family in Wo
  WO_WEALTH_AGENT_TOKEN  matches WEALTH_AGENT_TOKEN in /etc/wo/app.env
  WO_CA_CERT             optional path to self-signed CA cert (e.g. assets/certs/wo_ca.crt)
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_ENV_FILE = Path("~/.wo_wealth_agent.env").expanduser()


def _load_env_file(path: Path) -> None:
    """Populate os.environ from a simple KEY=VALUE env file without overriding existing vars."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and key not in os.environ:
            os.environ[key] = val


def _build_ssl_context(ca_cert: str | None, insecure: bool) -> ssl.SSLContext | None:
    if insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    if ca_cert:
        path = Path(ca_cert).expanduser()
        if not path.is_file():
            raise SystemExit(f"CA 证书文件不存在：{path}")
        return ssl.create_default_context(cafile=str(path))
    return None


def _request_json(
    method: str,
    url: str,
    *,
    token: str,
    payload: dict[str, Any] | None = None,
    ssl_ctx: ssl.SSLContext | None = None,
    no_proxy: bool = False,
    timeout: float = 30.0,
) -> dict[str, Any]:
    headers = {
        "Accept": "application/json",
        "X-Wealth-Agent-Token": token,
    }
    data: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    handlers: list[urllib.request.BaseHandler] = []
    if no_proxy:
        handlers.append(urllib.request.ProxyHandler({}))
    if ssl_ctx is not None:
        handlers.append(urllib.request.HTTPSHandler(context=ssl_ctx))
    opener = urllib.request.build_opener(*handlers)

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} 请求失败 ({url}):\n{body}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"无法连接后端 ({url}): {exc.reason}") from exc


def _resolve_required(args: argparse.Namespace) -> tuple[str, str, str]:
    base_url = (args.base_url or os.environ.get("WO_WEALTH_BASE_URL") or "").strip().rstrip("/")
    family_id = (args.family_id or os.environ.get("WO_WEALTH_FAMILY_ID") or "").strip()
    token = (args.token or os.environ.get("WO_WEALTH_AGENT_TOKEN") or "").strip()
    missing = [
        name
        for name, val in (
            ("--base-url / WO_WEALTH_BASE_URL", base_url),
            ("--family-id / WO_WEALTH_FAMILY_ID", family_id),
            ("--token / WO_WEALTH_AGENT_TOKEN", token),
        )
        if not val
    ]
    if missing:
        raise SystemExit("缺少必要配置：" + "、".join(missing))
    return base_url, family_id, token


def _load_json_input(file_arg: str) -> dict[str, Any]:
    raw = sys.stdin.read() if file_arg == "-" else Path(file_arg).read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise SystemExit("输入 JSON 顶层必须是对象")
    return data


def main() -> None:
    # Pre-parse optional --env-file so defaults below can read loaded env vars cleanly.
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--env-file", default=None)
    pre_args, _ = pre.parse_known_args()
    env_path = Path(pre_args.env_file).expanduser() if pre_args.env_file else DEFAULT_ENV_FILE
    _load_env_file(env_path)

    parser = argparse.ArgumentParser(
        description=(
            "Wo 家庭理财 Mac Antigravity 同步工具"
            "（pull-snapshot / push-metrics / push-briefing / record-trade / push-fundamentals / fix-holdings）"
        )
    )
    parser.add_argument(
        "--env-file",
        default=str(DEFAULT_ENV_FILE),
        help="私密环境配置文件路径（默认自动读取 ~/.wo_wealth_agent.env）",
    )
    parser.add_argument("--base-url", help="后端根地址（不含 /api/v1），默认取 WO_WEALTH_BASE_URL")
    parser.add_argument("--family-id", help="家庭 UUID，默认取 WO_WEALTH_FAMILY_ID")
    parser.add_argument("--token", help="Agent 同步密钥，默认取 WO_WEALTH_AGENT_TOKEN")
    parser.add_argument(
        "--ca-cert",
        default=os.environ.get("WO_CA_CERT"),
        help="可选：自签 CA 证书路径（如 assets/certs/wo_ca.crt）",
    )
    parser.add_argument("--insecure", action="store_true", help="跳过 TLS 证书校验（仅调试用）")
    parser.add_argument(
        "--no-proxy",
        action="store_true",
        default=os.environ.get("WO_WEALTH_NO_PROXY", "") in ("1", "true", "TRUE"),
        help="直连后端，忽略系统 HTTP(S)_PROXY 代理（国内直连服务器推荐开启）",
    )

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pull = sub.add_parser("pull-snapshot", help="拉取脱敏家庭持仓与估值快照 JSON")
    p_pull.add_argument("-o", "--output", help="写入目标文件（不填则打印到 stdout）")

    p_metrics = sub.add_parser("push-metrics", help="推送指数 10 年历史 PE/PB/ERP 分位数据")
    p_metrics.add_argument("--file", required=True, help="metrics JSON 文件路径（或 '-' 读 stdin）")

    p_brief = sub.add_parser("push-briefing", help="推送 Gemini 4 Neon 生成的结构化理财简报")
    p_brief.add_argument("--file", required=True, help="briefing JSON 文件路径（或 '-' 读 stdin）")
    p_brief.add_argument("--no-notify", action="store_true", help="写入但不发送手机推送通知")

    p_trade = sub.add_parser(
        "record-trade",
        help="录入对话同步的加仓/定投/减仓交易，原子更新持仓并写入决策日志",
    )
    p_trade.add_argument("--file", required=True, help="trade JSON 文件路径（或 '-' 读 stdin）")
    p_trade.add_argument("--no-notify", action="store_true", help="写入但不发送手机推送通知")

    p_fund = sub.add_parser(
        "push-fundamentals",
        help="批量同步各持仓基本面评级（healthy/watch/deteriorating）与止盈止损线",
    )
    p_fund.add_argument("--file", required=True, help="fundamentals JSON 文件路径（或 '-' 读 stdin）")

    p_fix = sub.add_parser(
        "fix-holdings",
        help="定向修正持仓脏数据（如 OCR 盈亏小数点错误或关闭旧支付宝定投标记）",
    )
    p_fix.add_argument("--file", required=True, help="holdings-fix JSON 文件路径（或 '-' 读 stdin）")

    args = parser.parse_args()
    base_url, family_id, token = _resolve_required(args)
    ssl_ctx = _build_ssl_context(args.ca_cert, args.insecure)
    prefix = f"{base_url}/api/v1/families/{family_id}/plugins/wealth/agent"

    if args.cmd == "pull-snapshot":
        envelope = _request_json(
            "GET", f"{prefix}/snapshot", token=token, ssl_ctx=ssl_ctx, no_proxy=args.no_proxy
        )
        pretty = json.dumps(envelope.get("data"), ensure_ascii=False, indent=2)
        if args.output:
            Path(args.output).write_text(pretty + "\n", encoding="utf-8")
            print(f"已保存脱敏快照到 {args.output}")
        else:
            print(pretty)
        return

    if args.cmd == "push-metrics":
        payload = _load_json_input(args.file)
        envelope = _request_json(
            "POST",
            f"{prefix}/watchlist-metrics",
            token=token,
            payload=payload,
            ssl_ctx=ssl_ctx,
            no_proxy=args.no_proxy,
        )
        items = envelope.get("data") or []
        print(f"已更新 {len(items)} 条观察清单估值信号")
        return

    if args.cmd == "push-briefing":
        payload = _load_json_input(args.file)
        if args.no_notify:
            payload["notify"] = False
        envelope = _request_json(
            "POST",
            f"{prefix}/briefings",
            token=token,
            payload=payload,
            ssl_ctx=ssl_ctx,
            no_proxy=args.no_proxy,
        )
        data = envelope.get("data") or {}
        print(f"已推送研报：{data.get('title')} (id={data.get('id')})")
        return

    if args.cmd == "record-trade":
        payload = _load_json_input(args.file)
        if args.no_notify:
            payload["notify"] = False
        envelope = _request_json(
            "POST",
            f"{prefix}/trades",
            token=token,
            payload=payload,
            ssl_ctx=ssl_ctx,
            no_proxy=args.no_proxy,
        )
        data = envelope.get("data") or {}
        holding = data.get("holding") or {}
        decision = data.get("decision") or {}
        verb = "新建并录入" if data.get("created_holding") else "更新并录入"
        print(
            f"已{verb}交易：{holding.get('name')} "
            f"(最新市值 ¥{holding.get('market_value')}, 决策日志 id={decision.get('id')})"
        )
        return

    if args.cmd == "push-fundamentals":
        payload = _load_json_input(args.file)
        envelope = _request_json(
            "POST",
            f"{prefix}/fundamentals",
            token=token,
            payload=payload,
            ssl_ctx=ssl_ctx,
            no_proxy=args.no_proxy,
        )
        items = envelope.get("data") or []
        print(f"已更新 {len(items)} 条持仓的基本面评级与风控线")
        return

    if args.cmd == "fix-holdings":
        payload = _load_json_input(args.file)
        envelope = _request_json(
            "POST",
            f"{prefix}/holdings-fix",
            token=token,
            payload=payload,
            ssl_ctx=ssl_ctx,
            no_proxy=args.no_proxy,
        )
        items = envelope.get("data") or []
        print(f"已修正 {len(items)} 条持仓数据")


if __name__ == "__main__":
    main()
