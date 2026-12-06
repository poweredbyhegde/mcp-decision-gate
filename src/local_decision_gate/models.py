from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Decision = Literal["allow", "block", "ask"]


@dataclass(frozen=True)
class ToolCall:
    tool: str
    arguments: dict[str, Any] = field(default_factory=dict)
    description: str | None = None
    context: str | None = None


@dataclass(frozen=True)
class GateDecision:
    decision: Decision
    reason: str
    source: Literal["rule", "judge", "fallback"]
    confidence: float | None = None
    matched_rule: str | None = None

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "decision": self.decision,
            "reason": self.reason,
            "source": self.source,
        }
        if self.confidence is not None:
            result["confidence"] = self.confidence
        if self.matched_rule is not None:
            result["matched_rule"] = self.matched_rule
        return result
