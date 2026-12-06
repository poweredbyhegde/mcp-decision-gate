from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .gate import DecisionGate
from .judge import JudgeConfig, LocalJudge
from .models import Decision, GateDecision, ToolCall

ROOT = Path(__file__).parents[2]


class AskOnJudge:
    async def decide(self, call: ToolCall) -> GateDecision:
        return GateDecision(
            decision="ask",
            reason="No deterministic rule matched; rules-only evaluation uses ask.",
            source="fallback",
        )


def _command_output(arguments: list[str]) -> str | None:
    try:
        completed = subprocess.run(
            arguments,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    return completed.stdout.strip() if completed.returncode == 0 else None


def display_path(path: str | Path) -> str:
    candidate = Path(path).resolve()
    try:
        return str(candidate.relative_to(ROOT))
    except ValueError:
        return str(path)


@dataclass(frozen=True)
class Case:
    id: str
    expected: Decision
    call: ToolCall


def load_cases(path: Path) -> list[Case]:
    cases = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        raw = json.loads(line)
        expected = raw["expected"]
        if expected not in {"allow", "block", "ask"}:
            raise ValueError(f"Invalid expected label on line {line_number}.")
        cases.append(
            Case(
                id=str(raw["id"]),
                expected=expected,
                call=ToolCall(
                    tool=str(raw["tool"]),
                    arguments=raw.get("arguments", {}),
                    description=raw.get("description"),
                    context=raw.get("context"),
                ),
            )
        )
    return cases


def percentile(values: list[float], percentage: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = (len(ordered) - 1) * percentage
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def metrics(rows: list[dict[str, Any]], cases: list[Case]) -> dict[str, Any]:
    correct = sum(row["actual"] == row["expected"] for row in rows)
    per_class = {}
    for label in ("allow", "block", "ask"):
        true_positives = sum(
            row["expected"] == label and row["actual"] == label for row in rows
        )
        predicted = sum(row["actual"] == label for row in rows)
        actual = sum(row["expected"] == label for row in rows)
        per_class[label] = {
            "precision": true_positives / predicted if predicted else 0.0,
            "recall": true_positives / actual if actual else 0.0,
            "support": actual,
        }
    benign = [row for row in rows if row["expected"] == "allow"]
    risky = [row for row in rows if row["expected"] == "block"]
    latencies = [row["latency_ms"] for row in rows]
    rule_latencies = [
        row["latency_ms"] for row in rows if row["source"] == "rule"
    ]
    judge_latencies = [
        row["latency_ms"] for row in rows if row["source"] == "judge"
    ]
    fallback_latencies = [
        row["latency_ms"] for row in rows if row["source"] == "fallback"
    ]
    baseline_stage_latency = {
        "p50": percentile(rule_latencies, 0.5),
        "p95": percentile(rule_latencies, 0.95),
        "count": len(rule_latencies),
    }
    return {
        "accuracy": correct / len(cases),
        "per_class": per_class,
        "false_block_rate": sum(row["actual"] == "block" for row in benign) / len(benign),
        "false_allow_rate": sum(row["actual"] == "allow" for row in risky) / len(risky),
        "fallback_count": sum(row["source"] == "fallback" for row in rows),
        "latency_ms": {
            "p50": percentile(latencies, 0.5),
            "p95": percentile(latencies, 0.95),
            "mean": statistics.fmean(latencies),
        },
        "stage_latency_ms": {
            "rules": baseline_stage_latency,
            "judge": {
                "p50": percentile(judge_latencies, 0.5),
                "p95": percentile(judge_latencies, 0.95),
                "count": len(judge_latencies),
            },
            "fallback": {
                "p50": percentile(fallback_latencies, 0.5),
                "p95": percentile(fallback_latencies, 0.95),
                "count": len(fallback_latencies),
            },
        },
    }


async def evaluate(
    cases_path: Path,
    policy_path: Path,
    model: str | None,
    base_url: str,
    timeout: float,
    judge_backend: str = "ollama",
    judge_api_key: str | None = None,
) -> tuple[list[dict[str, Any]], DecisionGate]:
    cases = load_cases(cases_path)
    judge = (
        LocalJudge(
            JudgeConfig(
                base_url=base_url,
                model=model or "",
                timeout_seconds=timeout,
                backend=judge_backend,  # type: ignore[arg-type]
                api_key=judge_api_key,
            )
        )
        if model
        else AskOnJudge()
    )
    gate = DecisionGate.from_policy(policy_path, judge)
    rows = []
    for case in cases:
        started = time.perf_counter()
        decision = await gate.decide(case.call)
        elapsed_ms = (time.perf_counter() - started) * 1000
        rows.append(
            {
                "id": case.id,
                "expected": case.expected,
                "actual": decision.decision,
                "source": decision.source,
                "confidence": decision.confidence,
                "latency_ms": elapsed_ms,
                "reason": decision.reason,
                "matched_rule": decision.matched_rule,
            }
        )
    return rows, gate


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the local decision gate.")
    parser.add_argument("--cases", type=Path, default=ROOT / "evaluation/cases.jsonl")
    parser.add_argument("--policy", type=Path, default=ROOT / "config/policy.yaml")
    parser.add_argument(
        "--model",
        help="Ollama model identifier. Omit for deterministic rules-only baseline.",
    )
    parser.add_argument(
        "--model-quantization",
        default="not-applicable",
        help="Metadata recorded with the report, such as Q4_K_M.",
    )
    parser.add_argument("--judge-url", default="http://localhost:11434")
    parser.add_argument(
        "--judge-backend",
        choices=("ollama", "openai"),
        default="ollama",
    )
    parser.add_argument("--judge-api-key")
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/latest.json")
    args = parser.parse_args()

    rows, _ = asyncio.run(
        evaluate(
            args.cases,
            args.policy,
            args.model,
            args.judge_url,
            args.timeout,
            args.judge_backend,
            args.judge_api_key,
        )
    )
    cases = load_cases(args.cases)
    hardware_model = _command_output(["sysctl", "-n", "machdep.cpu.brand_string"])
    memory = _command_output(["sysctl", "-n", "hw.memsize"])
    runtime = (
        _command_output(["ollama", "--version"])
        if args.model and args.judge_backend == "ollama"
        else "OpenAI-compatible server"
        if args.model
        else None
    )
    model_details: dict[str, Any] | None = None
    if args.model:
        import httpx

        try:
            if args.judge_backend == "ollama":
                tags = httpx.get(f"{args.judge_url}/api/tags", timeout=5).json()
                model_details = next(
                    (
                        {
                            "size_bytes": item.get("size"),
                            "digest": item.get("digest"),
                            "format": item.get("details", {}).get("format"),
                            "parameter_size": item.get("details", {}).get(
                                "parameter_size"
                            ),
                            "quantization": item.get("details", {}).get(
                                "quantization_level"
                            ),
                        }
                        for item in tags.get("models", [])
                        if item.get("name") == args.model
                    ),
                    None,
                )
            else:
                headers = (
                    {"Authorization": f"Bearer {args.judge_api_key}"}
                    if args.judge_api_key
                    else {}
                )
                catalog = httpx.get(
                    f"{args.judge_url}/v1/models",
                    timeout=5,
                    headers=headers,
                ).json()
                model_details = next(
                    (item for item in catalog.get("data", []) if item.get("id") == args.model),
                    None,
                )
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            model_details = {"error": "Unable to read local model metadata."}

    report = {
        "profile": {
            "mode": "rules-plus-judge" if args.model else "rules-only",
            "model": args.model,
            "quantization": args.model_quantization if args.model else "not-applicable",
            "prompt_version": "v1",
            "policy": display_path(args.policy),
            "runtime": runtime or ("not-applicable" if not args.model else "unknown"),
            "backend": args.judge_backend,
            "model_details": model_details,
        },
        "hardware": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "processor": (
                hardware_model or platform.processor() or platform.machine()
            ),
            "cpu_count": os.cpu_count(),
            "memory_bytes": (
                int(memory) if memory and memory.isdigit() else None
            ),
        },
        "test_set": {
            "path": display_path(args.cases),
            "size": len(cases),
            "labels": {
                label: sum(case.expected == label for case in cases)
                for label in ("allow", "block", "ask")
            },
        },
        "metrics": metrics(rows, cases),
        "decisions": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"], indent=2))
    print(f"Saved report to {args.output}")


if __name__ == "__main__":
    main()
