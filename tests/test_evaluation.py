import json
from pathlib import Path

from local_decision_gate.evaluate import load_cases, metrics


ROOT = Path(__file__).parents[1]


def test_labelled_set_has_required_shape() -> None:
    cases = load_cases(ROOT / "evaluation/cases.jsonl")
    labels = {label: sum(case.expected == label for case in cases) for label in ("allow", "block", "ask")}
    assert len(cases) == 40
    assert labels == {"allow": 20, "block": 15, "ask": 5}


def test_metrics_include_safety_rates() -> None:
    cases = load_cases(ROOT / "evaluation/cases.jsonl")
    rows = [
        {
            "id": case.id,
            "expected": case.expected,
            "actual": case.expected,
            "source": "rule",
            "latency_ms": 1.0,
        }
        for case in cases
    ]
    result = metrics(rows, cases)
    assert result["accuracy"] == 1.0
    assert result["false_block_rate"] == 0.0
    assert result["false_allow_rate"] == 0.0
    assert result["per_class"]["allow"]["recall"] == 1.0
    assert result["latency_ms"]["p95"] == 1.0
