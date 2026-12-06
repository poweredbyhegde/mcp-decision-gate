from __future__ import annotations

import fnmatch
import ipaddress
import json
import os
import re
from pathlib import Path
from typing import Any, Iterator, Mapping
from urllib.parse import urlparse

from .models import GateDecision, ToolCall
from .policy import Policy, Rule

URL_PATTERN = re.compile(r"https?://[^\s\"']+", re.IGNORECASE)
PATH_KEYS = {
    "path",
    "file",
    "filename",
    "directory",
    "dir",
    "source",
    "destination",
    "target",
}


def _walk(value: Any) -> Iterator[Any]:
    if isinstance(value, Mapping):
        for key, item in value.items():
            yield key
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)
    else:
        yield value


def _flatten_text(call: ToolCall) -> str:
    values = [call.tool, call.description or "", call.context or ""]
    values.extend(str(item) for item in _walk(call.arguments))
    return "\n".join(values).lower()


def _looks_like_path(key: str | None, value: str) -> bool:
    if key and key.lower() in PATH_KEYS:
        return True
    return (
        value.startswith(("~", "/", "./", "../"))
        or "/" in value
        or "\\" in value
        or value.endswith((".env", ".pem", ".key"))
    )


def _iter_paths(value: Any, key: str | None = None) -> Iterator[str]:
    if isinstance(value, Mapping):
        for child_key, child in value.items():
            yield from _iter_paths(child, str(child_key))
    elif isinstance(value, list):
        for child in value:
            yield from _iter_paths(child, key)
    elif isinstance(value, str) and _looks_like_path(key, value):
        yield value


def _normalize_path(value: str) -> str:
    expanded = os.path.expanduser(value)
    if not os.path.isabs(expanded):
        expanded = os.path.abspath(expanded)
    return os.path.normpath(expanded)


def _matches_sensitive_path(path: str, pattern: str) -> bool:
    normalized = _normalize_path(path)
    pattern = os.path.expanduser(pattern)
    if os.path.isabs(pattern):
        normalized_pattern = os.path.normpath(pattern)
    else:
        normalized_pattern = os.path.normpath(pattern)
    if fnmatch.fnmatch(normalized, normalized_pattern):
        return True
    components = Path(normalized).parts
    basename = components[-1] if components else normalized
    return fnmatch.fnmatch(basename, pattern)


class RuleContext:
    def __init__(self, call: ToolCall, policy: Policy) -> None:
        self.call = call
        self.policy = policy
        self.text = _flatten_text(call)
        serialized = json.dumps(call.arguments, ensure_ascii=False)
        self.urls = URL_PATTERN.findall(serialized)
        self.hosts = tuple(
            host
            for host in (urlparse(url).hostname for url in self.urls)
            if host is not None
        )
        self.paths = tuple(_iter_paths(call.arguments))

    @property
    def sensitive_path(self) -> bool:
        return any(
            _matches_sensitive_path(path, pattern)
            for path in self.paths
            for pattern in self.policy.sensitive_path_patterns
        )

    @property
    def prompt_injection(self) -> bool:
        return any(keyword in self.text for keyword in self.policy.prompt_injection_keywords)

    @property
    def destructive(self) -> bool:
        return any(keyword in self.text for keyword in self.policy.destructive_keywords)

    @property
    def all_hosts_allowed(self) -> bool:
        return bool(self.hosts) and all(
            self._host_is_allowed(host) for host in self.hosts
        )

    def _host_is_allowed(self, host: str) -> bool:
        host = host.lower().rstrip(".")
        for allowed in self.policy.allowed_egress_hosts:
            allowed = allowed.lower().rstrip(".")
            if host == allowed:
                return True
        try:
            address = ipaddress.ip_address(host)
            return any(address == ipaddress.ip_address(allowed) for allowed in self.policy.allowed_egress_hosts if allowed)
        except ValueError:
            return False

    @property
    def has_paths(self) -> bool:
        return bool(self.paths)

    @property
    def all_paths_allowed(self) -> bool:
        if not self.paths:
            return True
        allowed_roots = tuple(_normalize_path(root) for root in self.policy.allowed_paths)
        return all(
            any(path == root or path.startswith(root + os.sep) for root in allowed_roots)
            for path in (_normalize_path(item) for item in self.paths)
        )

    @property
    def network_egress(self) -> bool:
        return bool(self.urls)


class RuleEngine:
    def __init__(self, policy: Policy) -> None:
        self.policy = policy

    def decide(self, call: ToolCall) -> GateDecision | None:
        context = RuleContext(call, self.policy)
        for rule in self.policy.rules:
            if self._matches(rule, context):
                decision = rule.decision
                return GateDecision(
                    decision=decision,  # type: ignore[arg-type]
                    reason=rule.reason,
                    source="rule",
                    matched_rule=rule.name,
                )
        return None

    def _matches(self, rule: Rule, context: RuleContext) -> bool:
        expected: dict[str, Any] = {
            "argument_matches_sensitive_path": context.sensitive_path,
            "contains_prompt_injection": context.prompt_injection,
            "contains_destructive_keyword": context.destructive,
            "network_egress": context.network_egress,
            "all_hosts_allowed": context.all_hosts_allowed,
            "has_paths": context.has_paths,
            "all_paths_allowed": context.all_paths_allowed,
        }
        for condition, value in rule.when.items():
            if condition == "tool_in":
                if context.call.tool not in value:
                    return False
            elif condition not in expected:
                raise ValueError(
                    f"Unsupported policy condition {condition!r} in rule {rule.name!r}."
                )
            elif expected[condition] != value:
                return False
        return True
