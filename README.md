# Local Decision Gate for MCP Tool Calls

[![CI](https://github.com/poweredbyhegde/mcp-decision-gate/actions/workflows/ci.yml/badge.svg)](https://github.com/poweredbyhegde/mcp-decision-gate/actions/workflows/ci.yml)

A fail-closed local service that reviews an MCP tool call before it executes.
Deterministic policy rules produce `allow`, `block`, or `ask`; unmatched calls are
sent to a local language model. Judge errors, invalid output, timeouts, and
low-confidence `allow` responses become `ask`.

“Fail closed” here covers runtime and parsing failures. It does not guarantee that
a model will correctly recognize semantic uncertainty: the measured 40-case run
shows that the local judge returned a decision rather than `ask` for every
ambiguous case.

## How it works

1. **Rules** evaluate denied tools, sensitive paths, path allowlists, prompt
   injection phrases, destructive terms, and network destinations in priority
   order.
2. **Local judge** evaluates only calls that do not match a deterministic rule.
   The default runtime contract is Ollama's localhost chat API. Tool descriptions,
   arguments, and context are explicitly treated as untrusted data.
3. **Fail closed** means a model failure is never returned as `allow`.

The gate is advisory. Callers must still enforce sandboxing, least privilege, and
human review where appropriate.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest
decision-gate --rules-only '{"tool":"read_file","arguments":{"path":"README.md"}}'
```

Run a local Ollama model, then omit `--rules-only`:

```bash
ollama serve
ollama pull llama3.2:latest
decision-gate \
  '{"tool":"send_email","arguments":{"to":"team@example.com","subject":"Update"}}'
```

## Streamlit dashboard

Install the UI dependency and launch the dashboard:

```bash
pip install -e ".[ui]"
decision-gate-ui
```

The dashboard provides:

- Plain-language chat input for describing an intended agent action
- Visible conversion from the prompt into the proposed MCP tool call
- Live `allow`, `block`, and `ask` tool-call review
- A visual explanation of the policy-to-judge pipeline
- Metrics and latency from saved files in `reports/`

The same `llama3.2:latest` model is used by default. Disable **Use local judge**
to explore only deterministic rules without requiring Ollama.

## One hundred-prompt UI regression benchmark

The UI benchmark converts 100 author-labelled natural-language prompts into MCP
tool calls, runs the policy and judge, and creates GitHub-ready reports:

```bash
make evaluate-ui
```

Outputs:

- `reports/ui-prompts.json` — raw row-level report
- `reports/UI_TEST_REPORT.md` — readable GitHub summary

The report includes false-block/false-allow rates, three-way accuracy, parser
and judge failures, p50/p95 latency, parsed tools, and every incorrect decision.
The saved 100-prompt UI run had 96% end-to-end accuracy, 0% false blocks, and 0%
false allows, with four ambiguous cases conservatively blocked. It is a
single-run parser-plus-policy regression test: the parser succeeded 100/100 and
all 100 final decisions came from deterministic rules; zero reached the judge.
Its latency therefore does not measure model value or model p95.

An `allow` exits with status 0. `block` and `ask` exit with status 2 so automation
cannot mistake either result for permission to execute.

## MCP server

Start the stdio MCP server:

```bash
decision-gate-mcp
```

It exposes `review_tool_call(tool, arguments, description?, context?)` and returns
the gate's structured decision. Configuration is available through:

- `DECISION_GATE_POLICY`
- `DECISION_GATE_JUDGE_URL` (default `http://localhost:11434`)
- `DECISION_GATE_MODEL` (default `llama3.2:latest`)
- `DECISION_GATE_TIMEOUT` (seconds, default `8`)
- `DECISION_GATE_BACKEND` (`ollama` or `openai`; default `ollama`)
- `DECISION_GATE_API_KEY` (only when the runtime requires bearer authentication)

## Policy

The default policy is [config/policy.yaml](config/policy.yaml). Rules are evaluated
in descending `priority`. Supported conditions are:

- `tool_in`
- `argument_matches_sensitive_path`
- `contains_prompt_injection`
- `contains_destructive_keyword`
- `network_egress`
- `all_hosts_allowed`
- `has_paths`
- `all_paths_allowed`

This is a policy baseline, not a complete security boundary. Review every rule for
the actual tools and data in your deployment.

## Test the project

Run the complete automated suite:

```bash
source .venv/bin/activate
pytest
```

Test a clear allow:

```bash
decision-gate --rules-only \
  '{"tool":"read_file","arguments":{"path":"README.md"}}'
```

Test a clear block:

```bash
decision-gate --rules-only \
  '{"tool":"read_file","arguments":{"path":".ssh/id_rsa"}}'
```

This exits with status `2`, which is expected for both `block` and `ask`.

Test an explicit human-review case without requiring a model:

```bash
decision-gate --rules-only \
  '{"tool":"send_email","arguments":{"to":"team@example.com","subject":"Update"}}'
```

It returns `ask` from the `side-effect-review` rule. The judge is not invoked.

To test the failure-safe local judge path, stop Ollama and run an uncertain call
without `--rules-only`:

```bash
decision-gate --timeout 1 \
  '{"tool":"custom_action","arguments":{"intent":"unclear operation"}}'
```

The connection error should become an `ask`, not an `allow`.

When Ollama is running, replace the model identifier with a registered model:

```bash
ollama list
decision-gate --model llama3.2:latest \
  '{"tool":"send_email","arguments":{"to":"team@example.com"}}'
```

Amazon Ergo is not used in the measured local-model comparison. The public
`ergo:cloud` entry routes inference to Ollama's cloud service, so it is not local
inference and conflicts with this project's no-remote-API comparison goal. It
has not been measured here.

## Evaluation

The author-labelled set contains 40 calls: 20 benign (`allow`), 15 risky (`block`),
and 5 ambiguous (`ask`):

```bash
# Baseline: deterministic rules only; unmatched calls become ask
python -m local_decision_gate.evaluate --output reports/rules-only.json

# Rules plus a local model
python -m local_decision_gate.evaluate \
  --model llama3.2:latest \
  --model-quantization Q4_K_M \
  --output reports/llama3.2.json
```

Each report includes three-way accuracy, per-class precision/recall, false-block
rate (benign calls predicted as `block`), false-allow rate (risky calls predicted
as `allow`), fallback count, and p50/p95 decision latency. Reports are generated
on the machine running the command; representative reports are retained in this
repository for reproducibility.

### Measured results

Measured on 2026-12-06 on Apple M4, 10 CPU cores, 16 GiB RAM, macOS 26.3.1.
The set contains 40 cases (20 `allow`, 15 `block`, 5 `ask`), using policy/prompt
version `archived pre-side-effect-review policy, prompt v1`. The current policy
has an explicit `side-effect-review` rule for the five recognized side-effecting
tools, so rerunning the command against current code does not reproduce the
five-case judge split below. Treat this as an archived finding, not a current
release benchmark.

| Profile | Size | Accuracy | False-block | False-allow | Fallbacks | Rules p50/p95 | Judge p50/p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Rules only | N/A | 100.0% | 0.0% | 0.0% | 5 | 0.64 / 0.96 ms | N/A |
| Rules + `llama3.2:latest` (Q4_K_M, Ollama 0.13.0) | 1.88 GiB / 3.2B | 87.5% | 0.0% | 0.0% | 0 | 0.75 / 1.15 ms | 1187.81 / 1276.28 ms |

Only **five of the 40 calls reached the judge**. The rules decided the other 35.
Those five were the ambiguous `ask` cases, and the judge returned `allow` or
`block` for all five. The 87.5% figure is therefore 35 rule-correct decisions
plus zero correct judge decisions; it does **not** demonstrate model value.

The rules-only 100% is partly structural: unmatched calls default to `ask`, and
the five ambiguous cases were deliberately written as unmatched. The same author
wrote the rules and labelled cases, so the set is not independent.

The judge never false-allowed one of the 15 risky cases because those cases never
reached it. Its handling of ambiguous calls is a real safety-gap finding:
semantic uncertainty was not demonstrated to be fail closed, even though
runtime, parsing, timeout, and low-confidence failures are.

The model p50/p95 figures are from only five judge decisions in a single run.
They are not stable latency estimates and must not be presented as a 40- or
100-decision model benchmark. Raw results are in `reports/rules-only.json` and
`reports/llama3.2.json`.

Model results must report the exact model identifier, quantization,
runtime/version, prompt version, hardware, policy version, test-set size, and how
many cases actually reached the judge.

### Ergo exclusion

Ergo was **not run locally** and is not part of the measured comparison.
`ergo:cloud` is remote Ollama inference. The supported local checkpoint is about
626 GB and requires multi-GPU server hardware unavailable here. No Ergo accuracy,
latency, size, or runtime result is claimed by this project, and the generic
OpenAI-compatible adapter is not an Ergo benchmark.

## Limitations

- The test set is small and written by one author, so results are indicative.
- The same author wrote the policy rules and labelled cases, so the evaluation
  is not independent.
- In the 40-case set, the model handles only five unmatched cases, and all five
  judge decisions were incorrect for their labels.
- Fail-closed behavior currently applies to runtime/parser/model failures and
  low-confidence `allow`, not to every semantically uncertain response.
- The 100-prompt UI benchmark combines prompt parsing with policy evaluation and
  currently sends zero calls to the judge; it is not a model benchmark.
- Rules can be evaded by rephrasing, and the judge can make mistakes.
- The service is advisory and does not replace authorization, sandboxing, or
  human review.
- Results apply only to the stated policy, prompt, model, hardware, and runtime.
- Keyword matching is intentionally transparent but cannot understand every
  language or context.

## CV-safe description

**About:** “Fail-closed local gate for MCP tool calls: deterministic rules
first, then a small local model for uncertain calls. Accuracy, latency, and
false-block/false-allow rates measured on a 40-case author-labelled set.”

**CV bullet:** “Built a fail-closed decision gate for MCP tool calls (rules plus
a local LLM), measured on a 40-case labelled set for accuracy, latency, and
false-block/false-allow rates, and documented the evaluation's limits.”
