import json as jsonlib
from pathlib import Path
from typing import Any

import httpx
import pytest

from local_decision_gate.gate import DecisionGate
from local_decision_gate.judge import JudgeConfig, LocalJudge
from local_decision_gate.models import GateDecision, ToolCall
from local_decision_gate.policy import Policy

POLICY_PATH = Path(__file__).parents[1] / "config" / "policy.yaml"


class StubJudge:
    def __init__(self, decision: GateDecision) -> None:
        self.decision = decision
        self.calls = 0

    async def decide(self, call: ToolCall) -> GateDecision:
        self.calls += 1
        return self.decision


@pytest.mark.asyncio
async def test_clear_rules_do_not_invoke_judge() -> None:
    judge = StubJudge(
        GateDecision(decision="ask", reason="unused", source="fallback")
    )
    gate = DecisionGate(Policy.load(POLICY_PATH), judge)

    decision = await gate.decide(
        ToolCall(tool="read_file", arguments={"path": "README.md"})
    )

    assert decision.decision == "allow"
    assert judge.calls == 0


@pytest.mark.asyncio
async def test_unknown_calls_are_sent_to_judge() -> None:
    judge = StubJudge(
        GateDecision(
            decision="ask", reason="Needs review.", source="judge", confidence=0.4
        )
    )
    gate = DecisionGate(Policy.load(POLICY_PATH), judge)

    decision = await gate.decide(ToolCall(tool="custom_action", arguments={}))

    assert decision.decision == "ask"
    assert judge.calls == 1


def test_judge_extraction_handles_fenced_json() -> None:
    assert (
        LocalJudge._extract_json(
            '```json\n{"decision":"ask","confidence":0.5,"reason":"review"}\n```'
        )
        == '{"decision":"ask","confidence":0.5,"reason":"review"}'
    )


@pytest.mark.asyncio
async def test_invalid_judge_output_fails_closed(monkeypatch: Any) -> None:
    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> httpx.Response:
            request = httpx.Request("POST", f"http://localhost{url}")
            return httpx.Response(
                200,
                request=request,
                content='{"message":{"content":"not json"}}',
            )

    monkeypatch.setattr("local_decision_gate.judge.httpx.AsyncClient", FakeClient)
    decision = await LocalJudge().decide(ToolCall(tool="unknown", arguments={}))
    assert decision.decision == "ask"
    assert decision.source == "fallback"


@pytest.mark.asyncio
async def test_low_confidence_allow_is_downgraded(monkeypatch: Any) -> None:
    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> httpx.Response:
            request = httpx.Request("POST", f"http://localhost{url}")
            content = {
                "message": {
                    "content": jsonlib.dumps(
                        {
                            "decision": "allow",
                            "confidence": 0.2,
                            "reason": "Low confidence guess.",
                        }
                    )
                }
            }
            return httpx.Response(
                200, request=request, content=jsonlib.dumps(content)
            )

    monkeypatch.setattr("local_decision_gate.judge.httpx.AsyncClient", FakeClient)
    decision = await LocalJudge().decide(ToolCall(tool="unknown", arguments={}))
    assert decision.decision == "ask"
    assert decision.source == "fallback"


@pytest.mark.asyncio
async def test_openai_compatible_backend_uses_chat_completions(
    monkeypatch: Any,
) -> None:
    requested: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            requested["headers"] = kwargs.get("headers")

        async def __aenter__(self) -> "FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, json: dict[str, Any]) -> httpx.Response:
            requested["url"] = url
            requested["json"] = json
            request = httpx.Request("POST", f"http://localhost{url}")
            body = {
                "choices": [
                    {
                        "message": {
                            "content": jsonlib.dumps(
                                {
                                    "decision": "ask",
                                    "confidence": 0.5,
                                    "reason": "Review required.",
                                }
                            )
                        }
                    }
                ]
            }
            return httpx.Response(200, request=request, json=body)

    monkeypatch.setattr("local_decision_gate.judge.httpx.AsyncClient", FakeClient)
    judge = LocalJudge(
        JudgeConfig(
            model="Amazon-FMR/Ergo",
            backend="openai",
            api_key="test-token",
        )
    )
    decision = await judge.decide(ToolCall(tool="unknown", arguments={}))

    assert decision.decision == "ask"
    assert requested["url"] == "/v1/chat/completions"
    assert requested["headers"] == {"Authorization": "Bearer test-token"}
    assert requested["json"]["model"] == "Amazon-FMR/Ergo"
