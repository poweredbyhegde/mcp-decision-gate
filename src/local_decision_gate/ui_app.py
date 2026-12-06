from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import streamlit as st

from local_decision_gate.gate import AskOnUncertain, DecisionGate
from local_decision_gate.judge import JudgeConfig, LocalJudge
from local_decision_gate.models import GateDecision, ToolCall
from local_decision_gate.prompt_parser import LocalPromptParser

ROOT = Path(__file__).parents[2]
POLICY_PATH = ROOT / "config" / "policy.yaml"
REPORTS_PATH = ROOT / "reports"

DECISION_COLORS = {
    "allow": "#2E7D32",
    "block": "#C62828",
    "ask": "#EF6C00",
}


def run_decision(call: ToolCall, use_judge: bool, model: str, timeout: int) -> tuple[Any, float]:
    judge = (
        LocalJudge(
            JudgeConfig(
                base_url="http://localhost:11434",
                model=model,
                timeout_seconds=timeout,
            )
        )
        if use_judge
        else AskOnUncertain()
    )
    gate = DecisionGate.from_policy(POLICY_PATH, judge)
    started = time.perf_counter()
    decision = asyncio.run(gate.decide(call))
    elapsed_ms = (time.perf_counter() - started) * 1000
    return decision, elapsed_ms


def render_result(result: Any, elapsed_ms: float) -> None:
    color = DECISION_COLORS[result.decision]
    st.markdown(
        f"""
        <div style="padding:1.1rem;border-radius:0.75rem;border:2px solid {color};
                    background:{color}18">
          <div style="font-size:0.8rem;text-transform:uppercase;color:{color};
                      font-weight:700">Decision</div>
          <div style="font-size:2rem;font-weight:800;color:{color}">
            {result.decision.upper()}
          </div>
          <div style="margin-top:0.5rem">{result.reason}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    metric_columns = st.columns(3)
    metric_columns[0].metric("Elapsed", f"{elapsed_ms:.2f} ms")
    metric_columns[1].metric("Source", result.source)
    metric_columns[2].metric(
        "Confidence",
        f"{result.confidence:.0%}" if result.confidence is not None else "N/A",
    )
    if result.matched_rule:
        st.info(f"Matched policy rule: `{result.matched_rule}`")


def review_page() -> None:
    st.header("Review a tool call")
    st.caption(
        "Describe an intended action in plain language. The local parser converts it "
        "to an MCP tool call, then the policy and judge review it."
    )
    st.caption(
        "Try: “Read README.md”, “Delete .ssh/id_rsa”, or "
        "“Send an update to team@example.com”."
    )

    use_judge = st.toggle(
        "Use local judge",
        value=True,
        help="When disabled, unmatched calls return ask without invoking a model.",
    )
    settings = st.columns(2)
    model = settings[0].text_input("Ollama model", "llama3.2:latest")
    timeout = settings[1].number_input(
        "Judge timeout (seconds)", min_value=1, max_value=120, value=30
    )
    prompt = st.chat_input("Describe the action you want an agent to perform")
    if prompt:
        with st.chat_message("user"):
            st.write(prompt)
        with st.chat_message("assistant"):
            parser = LocalPromptParser(model=model, timeout_seconds=timeout)
            with st.spinner("Converting your request into a tool call..."):
                parsed = asyncio.run(parser.parse(prompt))
            if parsed.error or parsed.call is None:
                result = GateDecision(
                    decision="ask",
                    reason=parsed.error or "The request could not be converted safely.",
                    source="fallback",
                )
                render_result(result, 0.0)
                return

            st.markdown("#### Proposed MCP call")
            proposed_call = {
                "tool": parsed.call.tool,
                "arguments": parsed.call.arguments,
                "description": parsed.call.description,
                "context": parsed.call.context,
            }
            st.json(proposed_call)
            with st.spinner("Reviewing the proposed call..."):
                result, elapsed_ms = run_decision(
                    parsed.call, use_judge, model, timeout
                )
            render_result(result, elapsed_ms)
            with st.expander("Full trace"):
                st.json(
                    {
                        "prompt": prompt,
                        "parsed_call": proposed_call,
                        "output": result.as_dict(),
                        "elapsed_ms": elapsed_ms,
                    }
                )


def pipeline_page() -> None:
    st.header("Decision pipeline")
    st.caption("Deterministic rules are fast; only unmatched calls reach the model.")

    stages = [
        ("1", "MCP or CLI input", "A tool name, arguments, description, and context."),
        ("2", "ToolCall", "JSON is validated and converted into a typed object."),
        ("3", "Policy rules", "Sensitive paths, prompt injection, destructive terms, and egress."),
        ("4", "Matched?", "A matching rule returns allow or block immediately."),
        ("5", "Local judge", "An uncertain call is evaluated by the selected Ollama model."),
        ("6", "Safety fallback", "Timeout, HTTP error, invalid JSON, or low confidence returns ask."),
        ("7", "GateDecision", "The caller receives decision, reason, source, and confidence."),
    ]
    for number, title, description in stages:
        columns = st.columns([1, 12])
        columns[0].markdown(
            f"<div style='background:#2563EB;color:white;border-radius:999px;"
            f"text-align:center;padding:.45rem;font-weight:700'>{number}</div>",
            unsafe_allow_html=True,
        )
        columns[1].markdown(f"**{title}**  \n{description}")
        if number != "7":
            columns[1].markdown(
                "<div style='color:#64748B;margin-left:.2rem'>↓</div>",
                unsafe_allow_html=True,
            )

    st.subheader("Safety principle")
    st.warning(
        "A model or runtime failure can never produce `allow`. The result becomes "
        "`ask`, which callers must treat as requiring human review."
    )


def reports_page() -> None:
    st.header("Evaluation results")
    report_paths = sorted(REPORTS_PATH.glob("*.json"))
    if not report_paths:
        st.warning("No reports found. Run `make evaluate-local` first.")
        return

    labels = {path.name: path for path in report_paths}
    selected = st.selectbox("Saved report", list(labels))
    report = json.loads(labels[selected].read_text(encoding="utf-8"))
    metrics = report["metrics"]

    summary = st.columns(4)
    summary[0].metric("Three-way accuracy", f"{metrics['accuracy']:.1%}")
    summary[1].metric("False blocks", f"{metrics['false_block_rate']:.1%}")
    summary[2].metric("False allows", f"{metrics['false_allow_rate']:.1%}")
    summary[3].metric("Fallbacks", metrics["fallback_count"])

    st.subheader("Precision and recall")
    class_rows = [
        {
            "Decision": label.title(),
            "Precision": values["precision"],
            "Recall": values["recall"],
            "Support": values["support"],
        }
        for label, values in metrics["per_class"].items()
    ]
    st.dataframe(class_rows, hide_index=True, use_container_width=True)
    chart_data = {
        row["Decision"]: max(row["Precision"], row["Recall"])
        for row in class_rows
    }
    st.bar_chart(chart_data, y_label="Score", x_label="Decision", height=280)

    st.subheader("Latency")
    stage_latency = metrics.get("stage_latency_ms", {})
    latency_rows = [
        {
            "Stage": "Overall",
            "p50 ms": metrics["latency_ms"]["p50"],
            "p95 ms": metrics["latency_ms"]["p95"],
        }
    ]
    latency_rows.extend(
        {
            "Stage": stage.title(),
            "p50 ms": values["p50"],
            "p95 ms": values["p95"],
        }
        for stage, values in stage_latency.items()
        if values["count"]
    )
    st.dataframe(latency_rows, hide_index=True, use_container_width=True)

    st.subheader("Run profile")
    profile = report["profile"]
    hardware = report["hardware"]
    profile_columns = st.columns(3)
    profile_columns[0].metric("Model", str(profile.get("model") or "Rules only"))
    profile_columns[1].metric(
        "Test cases", str(report["test_set"]["size"])
    )
    profile_columns[2].metric("CPU", str(hardware.get("processor", "Unknown")))
    st.json({"profile": profile, "hardware": hardware})


st.set_page_config(
    page_title="Local Decision Gate",
    page_icon="🛡️",
    layout="wide",
)
st.title("Local Decision Gate")
st.caption("MCP tool-call review with deterministic rules and local model fallback.")

page = st.sidebar.radio(
    "Dashboard",
    ["Live review", "Decision pipeline", "Evaluation results"],
)
st.sidebar.markdown("---")
st.sidebar.caption("Default judge: `llama3.2:latest` on Ollama")

if page == "Live review":
    review_page()
elif page == "Decision pipeline":
    pipeline_page()
else:
    reports_page()
