# Model usage and cost: run 20261201-105615-60b1

Routing from `model-routing.yaml`. Prices are the ones in that file.

## Summary

| Model calls | Input tokens | Output tokens | Cost | Budget | Budget used | Same calls, all on premium | Saved by routing | Spent on rework |
|---|---|---|---|---|---|---|---|---|
| 39 | 16,773 | 2,013 | $0.0925 | $5.0000 | 1.8% | $0.4026 | $0.3101 (77%) | $0.0000 |

## By agent

| Agent | Tier | Model | Calls | Rejected | Input tokens | Output tokens | Cost | Share | Rework |
|---|---|---|---|---|---|---|---|---|---|
| test-designer | premium | `anthropic/claude-opus-5-5` | 1 | 0 | 908 | 490 | $0.0504 | 54% | $0.0000 |
| manual-executor | economy | `anthropic/claude-haiku-5-5` | 29 | 0 | 12,067 | 419 | $0.0142 | 15% | $0.0000 |
| execution-checker | standard | `anthropic/claude-sonnet-5-5` | 8 | 0 | 1,810 | 147 | $0.0076 | 8% | $0.0000 |
| automation-engineer | standard | `anthropic/claude-sonnet-5-5` | 1 | 0 | 1,988 | 957 | $0.0203 | 22% | $0.0000 |

## Why each agent is on its tier

| Agent | Tier | Reason given by the QA |
|---|---|---|
| test-designer | premium | One or two calls per run, and everything downstream inherits the quality of the scenarios. |
| manual-executor | economy | The most calls by far. Each one is a single constrained JSON action, validated, and re-checked by another agent. |
| execution-checker | standard | The independent judgement on every result. Deliberately a different model from the executor. |
| automation-engineer | standard | Code generation from recorded actions; the output is statically reviewed and executed before it counts. |

## Recommendations

| Agent | Action | Basis |
|---|---|---|
| test-designer | **DOWNGRADE CANDIDATE** | no rejected output and no rework on premium. Trial the standard tier (anthropic/claude-sonnet-5-5): $0.0403 less per run at these token counts. Keep the change only if the gates and the checker's agreement do not get worse. |
| manual-executor | **KEEP** | cheapest tier, no rejected output, no rework |
| execution-checker | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0051 less per run at these token counts. Keep the change only if the gates and the checker's agreement do not get worse. |
| automation-engineer | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0135 less per run at these token counts. Keep the change only if the gates and the checker's agreement do not get worse. |

A recommendation is a prompt for a trial, not a change. The routing file is a rule file: only a person edits it, and one clean run is not enough evidence to move a tier.

## Notes

- Token counts are estimates (4 characters per token): the offline stand-in reports no usage. With a real model the provider's own counts are used.
