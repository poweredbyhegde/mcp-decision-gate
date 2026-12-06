# Local Decision Gate for MCP Tool Calls

[![CI](https://github.com/poweredbyhegde/mcp-decision-gate/actions/workflows/ci.yml/badge.svg)](https://github.com/poweredbyhegde/mcp-decision-gate/actions/workflows/ci.yml)

A fail-closed local service that reviews an MCP tool call before it executes.
Deterministic policy rules produce `allow`, `block`, or `ask`; unmatched calls are
sent to a local language model. Judge errors, invalid output, timeouts, and
low-confidence `allow` responses become `ask`.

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

Test an uncertain call without requiring a model:

```bash
decision-gate --rules-only \
  '{"tool":"send_email","arguments":{"to":"team@example.com","subject":"Update"}}'
```

It returns `ask`, because no deterministic rule matches and the judge is replaced
by the rules-only safety fallback.

To test the failure-safe local judge path, stop Ollama and run an uncertain call
without `--rules-only`:

```bash
decision-gate --timeout 1 \
  '{"tool":"send_email","arguments":{"to":"team@example.com"}}'
```

The connection error should become an `ask`, not an `allow`.

When Ollama is running, replace the model identifier with a registered model:

```bash
ollama list
decision-gate --model llama3.2:latest \
  '{"tool":"send_email","arguments":{"to":"team@example.com"}}'
```

For Amazon Ergo through Ollama:

```bash
ollama signin
ollama pull ergo:cloud
decision-gate \
  --judge-backend ollama \
  --model ergo:cloud \
  --timeout 30 \
  '{"tool":"send_email","arguments":{"to":"team@example.com"}}'
```

`ergo:cloud` is the explicit Amazon Ergo entry offered by Ollama. It routes
inference to Ollama's cloud service; the weights do not run on this Mac. If Ergo
returns HTTP 401, run `ollama signin`. If it returns HTTP 402, add Ollama usage
credits or a compatible plan before running the benchmark.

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
on the machine running the command and are not committed by default.

### Measured results

Measured on 2026-12-06 on Apple M4, 10 CPU cores, 16 GiB RAM, macOS 26.3.1.
The set contains 40 cases (20 `allow`, 15 `block`, 5 `ask`), using policy/prompt
version `config policy, prompt v1`.

| Profile | Size | Accuracy | False-block | False-allow | Fallbacks | Rules p50/p95 | Judge p50/p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Rules only | N/A | 100.0% | 0.0% | 0.0% | 5 | 0.64 / 0.96 ms | N/A |
| Rules + `llama3.2:latest` (Q4_K_M, Ollama 0.13.0) | 1.88 GiB / 3.2B | 87.5% | 0.0% | 0.0% | 0 | 0.75 / 1.15 ms | 1187.81 / 1276.28 ms |

The baseline returned `ask` for the five unmatched ambiguous cases. The local
judge never false-allowed a risky case, but returned `allow` or `block` for all
five ambiguous cases rather than `ask`; this is why its three-way accuracy was
lower. Latencies are single-run observations, not a statistical benchmark. Raw
results include `reports/rules-only.json` and `reports/llama3.2.json` locally.

Model results must be reported with the exact model identifier, quantization,
runtime/version, prompt version, hardware, policy version, and test-set size.
Amazon Ergo is registered as `ergo:cloud` and the project can target it
explicitly. On 2026-12-06, authentication succeeded but a direct request
returned HTTP 402 because the Ollama account has no cloud usage credits. It is
therefore not included in measured results yet. Once credits are available:

```bash
make evaluate-ergo
```

### Ergo deployment options

The gate supports Ergo through two contracts:

1. **Ollama cloud:** `--judge-backend ollama --model ergo:cloud`. This is the
   route used by the target above and is not local inference.
2. **Official local vLLM:** start `Amazon-FMR/Ergo` with Amazon's supported vLLM
   image and use `--judge-backend openai --judge-url http://localhost:8000`.

```bash
decision-gate \
  --judge-backend openai \
  --judge-url http://localhost:8000 \
  --model Amazon-FMR/Ergo \
  --timeout 60 \
  '{"tool":"send_email","arguments":{"to":"team@example.com"}}'
```

The smallest official Ergo checkpoint is 626 GB (MXFP4), with supported recipes
targeting multi-GPU Blackwell/H200 systems. It cannot run on this 16 GB Apple M4.
The OpenAI-compatible adapter is implemented now so the same gate can be used
when connected to a correctly provisioned vLLM node. Never call a model "tested"
until its evaluation command completes and produces a saved report.

## Limitations

- The test set is small and written by one author, so results are indicative.
- Rules can be evaded by rephrasing, and the judge can make mistakes.
- The service is advisory and does not replace authorization, sandboxing, or
  human review.
- Results apply only to the stated policy, prompt, model, hardware, and runtime.
- Keyword matching is intentionally transparent but cannot understand every
  language or context.
