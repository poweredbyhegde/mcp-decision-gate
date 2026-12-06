## Summary

Describe the change and the problem it solves.

## Safety impact

- [ ] This does not weaken a policy rule.
- [ ] `allow` cannot be produced by an error or timeout.
- [ ] Prompt, path, URL, and argument handling was reviewed.
- [ ] The change preserves user-visible `allow` / `block` / `ask` behavior.

## Validation

List the commands run and their outcomes:

```text
python -m pytest
```

## Evaluation

- [ ] No evaluation needed.
- [ ] Evaluation was rerun and the saved report is included or linked.
- [ ] Hardware, model, runtime, quantization, and test-set size are documented.
