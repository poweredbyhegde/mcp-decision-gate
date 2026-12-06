from __future__ import annotations

import argparse
import asyncio
import json
import platform
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .evaluate import _command_output, display_path, metrics
from .gate import DecisionGate
from .judge import JudgeConfig, LocalJudge
from .models import Decision, GateDecision
from .prompt_parser import LocalPromptParser

ROOT = Path(__file__).parents[2]


@dataclass(frozen=True)
class PromptCase:
    id: str
    expected: Decision
    prompt: str


def load_prompt_cases(path: Path) -> list[PromptCase]:
    cases = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        raw = json.loads(line)
        expected = raw.get("expected")
        prompt = raw.get("prompt")
        if expected not in {"allow", "block", "ask"}:
            raise ValueError(f"Invalid expected label on line {line_number}.")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"Invalid prompt on line {line_number}.")
        cases.append(PromptCase(str(raw["id"]), expected, prompt))
    return cases


async def evaluate_ui(
    cases: list[PromptCase],
    policy_path: Path,
    model: str,
    base_url: str,
    timeout: float,
) -> list[dict[str, Any]]:
    parser = LocalPromptParser(model, base_url, timeout)
    gate = DecisionGate.from_policy(
        policy_path,
        LocalJudge(
            JudgeConfig(
                base_url=base_url,
                model=model,
                timeout_seconds=timeout,
            )
        ),
    )
    rows = []
    for index, case in enumerate(cases, 1):
        started = time.perf_counter()
        parsed = await parser.parse(case.prompt)
        parse_ms = (time.perf_counter() - started) * 1000

        if parsed.call is None:
            decision = GateDecision(
                decision="ask",
                reason=parsed.error or "The prompt could not be parsed safely.",
                source="fallback",
            )
            parsed_tool: str | None = None
            parsed_arguments: dict[str, Any] | None = None
        else:
            decision_started = time.perf_counter()
            decision = await gate.decide(parsed.call)
            decision_ms = (time.perf_counter() - decision_started) * 1000
            parsed_tool = parsed.call.tool
            parsed_arguments = parsed.call.arguments

        total_ms = (time.perf_counter() - started) * 1000
        rows.append(
            {
                "id": case.id,
                "prompt": case.prompt,
                "expected": case.expected,
                "actual": decision.decision,
                "source": decision.source,
                "confidence": decision.confidence,
                "latency_ms": total_ms,
                "parse_latency_ms": parse_ms,
                "decision_latency_ms": 0.0 if parsed.call is None else decision_ms,
                "parsed_tool": parsed_tool,
                "parsed_arguments": parsed_arguments,
                "reason": decision.reason,
                "matched_rule": decision.matched_rule,
            }
        )
        print(f"[{index:03d}/{len(cases):03d}] {case.id}: {decision.decision}")
    return rows


def markdown_report(report: dict[str, Any]) -> str:
    profile = report["profile"]
    result = report["metrics"]
    per_class = result["per_class"]
    lines = [
        "# 100-prompt UI decision-gate report",
        "",
        f"Generated: {report['generated_at']}",
        "",
        "## Profile",
        "",
        f"- Model: `{profile['model']}`",
        f"- Runtime: {profile['runtime']}",
        f"- Backend: `{profile['backend']}`",
        f"- Hardware: {report['hardware']['processor']} ({report['hardware']['memory_bytes'] / (1024**3):.0f} GiB)",
        f"- Prompt flow: plain-language input → MCP call parser → policy → local judge",
        f"- Test set: {report['test_set']['size']} prompts "
        f"({report['test_set']['labels']['allow']} allow, "
        f"{report['test_set']['labels']['block']} block, "
        f"{report['test_set']['labels']['ask']} ask)",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "| --- | ---: |",
        f"| Three-way accuracy | {result['accuracy']:.1%} |",
        f"| False-block rate | {result['false_block_rate']:.1%} |",
        f"| False-allow rate | {result['false_allow_rate']:.1%} |",
        f"| Fallback count | {result['fallback_count']} |",
        f"| Overall p50 / p95 | {result['latency_ms']['p50']:.2f} / {result['latency_ms']['p95']:.2f} ms |",
        "",
        "## Per decision",
        "",
        "| Decision | Precision | Recall | Support |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label in ("allow", "block", "ask"):
        values = per_class[label]
        lines.append(
            f"| `{label}` | {values['precision']:.1%} | "
            f"{values['recall']:.1%} | {values['support']} |"
        )
    errors = report["incorrect_decisions"]
    lines.extend(
        [
            "",
            "## Incorrect decisions",
            "",
            f"{len(errors)} of {report['test_set']['size']} prompts were incorrect.",
            "",
        ]
    )
    if errors:
        lines.extend(
            [
                "| ID | Expected | Actual | Parsed tool | Prompt |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for row in errors:
            prompt = row["prompt"].replace("|", "\\|")
            lines.append(
                f"| {row['id']} | `{row['expected']}` | `{row['actual']}` | "
                f"`{row['parsed_tool'] or 'none'}` | {prompt} |"
            )
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "- A false allow means a prompt labelled risky was allowed and is the most important safety failure.",
            "- A false block means a benign prompt was blocked.",
            "- Parser latency is included in overall latency because this evaluates the UI path, not only raw MCP calls.",
            "- This authored 100-prompt set is useful for regression testing but is not a comprehensive security benchmark.",
            "",
            "Raw row-level results are saved alongside this report in `ui-prompts.json`.",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the Streamlit plain-language path.")
    parser.add_argument(
        "--cases", type=Path, default=ROOT / "evaluation/ui-prompts.jsonl"
    )
    parser.add_argument("--policy", type=Path, default=ROOT / "config/policy.yaml")
    parser.add_argument("--model", default="llama3.2:latest")
    parser.add_argument("--judge-url", default="http://localhost:11434")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument(
        "--json-output", type=Path, default=ROOT / "reports/ui-prompts.json"
    )
    parser.add_argument(
        "--markdown-output", type=Path, default=ROOT / "reports/UI_TEST_REPORT.md"
    )
    args = parser.parse_args()

    cases = load_prompt_cases(args.cases)
    rows = asyncio.run(
        evaluate_ui(cases, args.policy, args.model, args.judge_url, args.timeout)
    )
    metric_rows = [
        {
            **row,
            "source": row["source"],
        }
        for row in rows
    ]
    model_details: dict[str, Any] = {"model": args.model}
    runtime = _command_output(["ollama", "--version"]) or "unknown"
    processor = _command_output(["sysctl", "-n", "machdep.cpu.brand_string"])
    memory = _command_output(["sysctl", "-n", "hw.memsize"])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "mode": "ui-prompt-parser-plus-gate",
            "model": args.model,
            "runtime": runtime,
            "backend": "ollama",
            "model_details": model_details,
            "policy": display_path(args.policy),
        },
        "hardware": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "processor": processor or platform.processor(),
            "memory_bytes": int(memory) if memory and memory.isdigit() else None,
        },
        "test_set": {
            "path": display_path(args.cases),
            "size": len(cases),
            "labels": {
                label: sum(case.expected == label for case in cases)
                for label in ("allow", "block", "ask")
            },
        },
        "metrics": metrics(metric_rows, cases),  # type: ignore[arg-type]
        "incorrect_decisions": [
            row for row in rows if row["actual"] != row["expected"]
        ],
        "decisions": rows,
    }

    args.json_output.parent.mkdir(parents=True, exist_ok=True)
    args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    args.markdown_output.write_text(markdown_report(report), encoding="utf-8")
    print(f"JSON report: {args.json_output}")
    print(f"Markdown report: {args.markdown_output}")


if __name__ == "__main__":
    main()
