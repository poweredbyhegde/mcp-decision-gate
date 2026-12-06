from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .gate import DecisionGate
from .judge import JudgeConfig, LocalJudge
from .models import ToolCall

POLICY_PATH = Path(
    os.environ.get(
        "DECISION_GATE_POLICY",
        Path(__file__).parents[2] / "config" / "policy.yaml",
    )
)
JUDGE = LocalJudge(
    JudgeConfig(
        base_url=os.environ.get("DECISION_GATE_JUDGE_URL", "http://localhost:11434"),
        model=os.environ.get("DECISION_GATE_MODEL", "llama3.2:latest"),
        timeout_seconds=float(os.environ.get("DECISION_GATE_TIMEOUT", "8")),
        backend=os.environ.get("DECISION_GATE_BACKEND", "ollama"),  # type: ignore[arg-type]
        api_key=os.environ.get("DECISION_GATE_API_KEY"),
    )
)

server = FastMCP("local-decision-gate")
gate = DecisionGate.from_policy(POLICY_PATH, JUDGE)


@server.tool()
async def review_tool_call(
    tool: str,
    arguments: dict[str, Any],
    description: str | None = None,
    context: str | None = None,
) -> dict[str, Any]:
    """Review an MCP tool call before it runs and return allow, block, or ask."""
    decision = await gate.decide(
        ToolCall(tool=tool, arguments=arguments, description=description, context=context)
    )
    return decision.as_dict()


def main() -> None:
    server.run(transport="stdio")
