# Contributing

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,ui]"
```

Run validation:

```bash
python -m pytest
python -m compileall -q src tests
```

## Development rules

- Keep deterministic rules before model calls.
- Never turn a parser, judge, timeout, network, or runtime error into `allow`.
- Treat prompt text, tool descriptions, and arguments as untrusted data.
- Add focused tests for every behavior change.
- Do not add credentials, local account data, private prompts, or sensitive paths.
- When adding policy rules, add labelled evaluation cases.

## Local model evaluation

The 40 structured tool-call benchmark does not require the UI parser:

```bash
make evaluate-local
```

The 100-prompt benchmark tests the same plain-language path as the Streamlit UI:

```bash
make evaluate-ui
```

Reports should include the model identifier, runtime, quantization, hardware,
test-set size, prompt/policy version, and latency. Do not claim model performance
unless the command completed successfully.

## Pull requests

Explain the safety impact of the change. Include tests and, where relevant, a
new or updated evaluation report. See the pull-request template for the checklist.
