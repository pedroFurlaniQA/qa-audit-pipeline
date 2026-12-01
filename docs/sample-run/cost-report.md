# Model usage and cost: run 20261201-111142-a157

Routing from `model-routing.yaml`. Prices are the ones in that file.

## Summary

| Model calls | Input tokens | Output tokens | Cost | Budget | Budget used | Same calls, all on premium | Saved by routing | Spent on rework |
|---|---|---|---|---|---|---|---|---|
| 41 | 17,827 | 2,312 | $0.1036 | $5.0000 | 2.1% | $0.4408 | $0.3372 (77%) | $0.0000 |

## By agent

| Agent | Tier | Model | Calls | Rejected | Input tokens | Output tokens | Cost | Share | Rework |
|---|---|---|---|---|---|---|---|---|---|
| test-designer | premium | `anthropic/claude-opus-5-5` | 1 | 0 | 947 | 541 | $0.0548 | 53% | $0.0000 |
| manual-executor | economy | `anthropic/claude-haiku-5-5` | 29 | 0 | 12,117 | 419 | $0.0142 | 14% | $0.0000 |
| execution-checker | standard | `anthropic/claude-sonnet-5-5` | 9 | 0 | 2,065 | 171 | $0.0088 | 8% | $0.0000 |
| bug-analyst | standard | `anthropic/claude-sonnet-5-5` | 1 | 0 | 667 | 180 | $0.0047 | 5% | $0.0000 |
| automation-engineer | standard | `anthropic/claude-sonnet-5-5` | 1 | 0 | 2,031 | 1,001 | $0.0211 | 20% | $0.0000 |

## Why each agent is on its tier

| Agent | Tier | Reason given by the QA |
|---|---|---|
| test-designer | premium | One or two calls per run, and everything downstream inherits the quality of the scenarios. |
| manual-executor | economy | The most calls by far. Each one is a single constrained JSON action, validated, and re-checked by another agent. |
| execution-checker | standard | The independent judgement on every result. Deliberately a different model from the executor. |
| bug-analyst | standard | Rare calls, one per failed scenario. It writes a hypothesis that a QA engineer judges; the facts in the bug report are computed. |
| automation-engineer | standard | Code generation from recorded actions; the output is statically reviewed and executed before it counts. |

## Recommendations

| Agent | Action | Basis |
|---|---|---|
| test-designer | **DOWNGRADE CANDIDATE** | no rejected output and no rework on premium. Trial the standard tier (anthropic/claude-sonnet-5-5): $0.0438 less per run at these token counts. Keep the change only if the gates and the checker's agreement do not get worse. |
| manual-executor | **KEEP** | cheapest tier, no rejected output, no rework |
| execution-checker | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0058 less per run at these token counts. Keep the change only if the gates and the checker's agreement do not get worse. |
| bug-analyst | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0031 less per run at these token counts. Keep the change only if the gates and the checker's agreement do not get worse. |
| automation-engineer | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0141 less per run at these token counts. Keep the change only if the gates and the checker's agreement do not get worse. |

A recommendation is a prompt for a trial, not a change. The routing file is a rule file: only a person edits it, and one clean run is not enough evidence to move a tier.

## Notes

- Token counts are estimates (4 characters per token): the offline stand-in reports no usage. With a real model the provider's own counts are used.
