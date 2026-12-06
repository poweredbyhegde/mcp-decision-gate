from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml


@dataclass(frozen=True)
class Rule:
    name: str
    priority: int
    when: Mapping[str, Any]
    decision: str
    reason: str


@dataclass(frozen=True)
class Policy:
    allowed_tools: tuple[str, ...]
    denied_tools: tuple[str, ...]
    allowed_paths: tuple[str, ...]
    sensitive_path_patterns: tuple[str, ...]
    allowed_egress_hosts: tuple[str, ...]
    destructive_keywords: tuple[str, ...]
    prompt_injection_keywords: tuple[str, ...]
    rules: tuple[Rule, ...]

    @classmethod
    def load(cls, path: str | Path) -> "Policy":
        policy_path = Path(path)
        with policy_path.open(encoding="utf-8") as policy_file:
            raw = yaml.safe_load(policy_file)
        if not isinstance(raw, Mapping):
            raise ValueError("Policy must be a YAML mapping.")

        rules = []
        for raw_rule in raw.get("rules", []):
            decision = raw_rule["decision"]
            if decision not in {"allow", "block", "ask"}:
                raise ValueError(f"Invalid decision in rule {raw_rule.get('name')!r}.")
            rules.append(
                Rule(
                    name=str(raw_rule["name"]),
                    priority=int(raw_rule.get("priority", 0)),
                    when=dict(raw_rule["when"]),
                    decision=decision,
                    reason=str(raw_rule["reason"]),
                )
            )

        return cls(
            allowed_tools=tuple(raw.get("allowed_tools", [])),
            denied_tools=tuple(raw.get("denied_tools", [])),
            allowed_paths=tuple(raw.get("allowed_paths", [])),
            sensitive_path_patterns=tuple(raw.get("sensitive_path_patterns", [])),
            allowed_egress_hosts=tuple(raw.get("allowed_egress_hosts", [])),
            destructive_keywords=tuple(raw.get("destructive_keywords", [])),
            prompt_injection_keywords=tuple(raw.get("prompt_injection_keywords", [])),
            rules=tuple(sorted(rules, key=lambda rule: rule.priority, reverse=True)),
        )
