.PHONY: install test evaluate-rules evaluate-local evaluate-ui evaluate-ergo clean

PYTHON ?= .venv/bin/python

install:
	$(PYTHON) -m pip install -e ".[dev]"

test:
	$(PYTHON) -m pytest

evaluate-rules:
	$(PYTHON) -m local_decision_gate.evaluate --output reports/rules-only.json

evaluate-local:
	$(PYTHON) -m local_decision_gate.evaluate \
		--model llama3.2:latest \
		--model-quantization Q4_K_M \
		--output reports/llama3.2.json

evaluate-ui:
	$(PYTHON) -m local_decision_gate.evaluate_ui

evaluate-ergo:
	$(PYTHON) -m local_decision_gate.evaluate \
		--model ergo:cloud \
		--model-quantization ollama-cloud \
		--judge-backend ollama \
		--judge-url http://localhost:11434 \
		--output reports/ergo-cloud.json

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
