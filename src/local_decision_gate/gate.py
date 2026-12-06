from __future__ import annotations

from pathlib import Path

from .judge import Judge, JudgeConfig, LocalJudge
from .models import GateDecision, ToolCall
from .policy import Policy
from .rules import RuleEngine


class AskOnUncertain:
    async def decide(self, call: ToolCall) -> GateDecision:
        return GateDecision(
            decision="ask",
            reason="No deterministic rule matched; review is required.",
            source="fallback",
        )


class DecisionGate:
    def __init__(self, policy: Policy, judge: Judge | None = None) -> None:
        self.rules = RuleEngine(policy)
        self.judge = judge or LocalJudge(JudgeConfig())

    @classmethod
    def from_policy(cls, path: str | Path, judge: Judge | None = None) -> "DecisionGate":
        return cls(Policy.load(path), judge)

    async def decide(self, call: ToolCall) -> GateDecision:
        rule_decision = self.rules.decide(call)
        if rule_decision is not None:
            return rule_decision
        return await self.judge.decide(call)
