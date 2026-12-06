from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from .gate import AskOnUncertain, DecisionGate
from .judge import JudgeConfig, LocalJudge
from .models import ToolCall

DEFAULT_POLICY = Path(__file__).parents[2] / "config" / "policy.yaml"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Review one MCP tool call locally.")
    parser.add_argument(
        "call",
        nargs="?",
        help='JSON file or JSON object with tool, arguments, description, and context.',
    )
    parser.add_argument("--policy", default=str(DEFAULT_POLICY))
    parser.add_argument("--judge-url", default="http://localhost:11434")
    parser.add_argument("--model", default="llama3.2:latest")
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument(
        "--judge-backend",
        choices=("ollama", "openai"),
        default="ollama",
        help="ollama uses /api/chat; openai targets /v1/chat/completions (vLLM).",
    )
    parser.add_argument("--judge-api-key")
    parser.add_argument("--rules-only", action="store_true")
    return parser


async def _run(args: argparse.Namespace) -> int:
    if args.call is None:
        raw = await asyncio.to_thread(lambda: __import__("sys").stdin.read())
    else:
        candidate = Path(args.call)
        raw = candidate.read_text(encoding="utf-8") if candidate.exists() else args.call
    payload: Any = json.loads(raw)
    if not isinstance(payload, dict) or not isinstance(payload.get("tool"), str):
        raise ValueError("Call must be a JSON object containing a string 'tool'.")
    arguments = payload.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ValueError("Call 'arguments' must be a JSON object.")

    call = ToolCall(
        tool=payload["tool"],
        arguments=arguments,
        description=payload.get("description"),
        context=payload.get("context"),
    )
    judge = AskOnUncertain()
    if not args.rules_only:
        judge = LocalJudge(
            JudgeConfig(
                base_url=args.judge_url,
                model=args.model,
                timeout_seconds=args.timeout,
                backend=args.judge_backend,
                api_key=args.judge_api_key,
            )
        )
    gate = DecisionGate.from_policy(args.policy, judge)
    decision = await gate.decide(call)
    print(json.dumps(decision.as_dict(), indent=2))
    return 0 if decision.decision == "allow" else 2


def main() -> None:
    raise SystemExit(asyncio.run(_run(_parser().parse_args())))
