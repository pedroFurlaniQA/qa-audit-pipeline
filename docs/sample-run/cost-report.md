# Model usage and cost: run 20261201-115140-f28f

Routing from `model-routing.yaml`. Prices are the ones in that file.

## Summary

| Model calls | Input tokens | Output tokens | Cost | Budget | Budget used | Same calls, all on premium | Saved by routing | Spent on rework |
|---|---|---|---|---|---|---|---|---|
| 46 | 63,260 | 2,616 | $0.1924 | $5.0000 | 3.8% | $1.1451 | $0.9527 (83%) | $0.0000 |

## By agent

| Agent | Tier | Model | Calls | Rejected | Input tokens | Output tokens | Cost | Share | Rework |
|---|---|---|---|---|---|---|---|---|---|
| test-designer | premium | `anthropic/claude-opus-5-5` | 1 | 0 | 2,557 | 625 | $0.0852 | 44% | $0.0000 |
| manual-executor | economy | `anthropic/claude-haiku-5-5` | 33 | 0 | 50,076 | 468 | $0.0524 | 27% | $0.0000 |
| execution-checker | standard | `anthropic/claude-sonnet-5-5` | 10 | 0 | 6,418 | 186 | $0.0220 | 11% | $0.0000 |
| bug-analyst | standard | `anthropic/claude-sonnet-5-5` | 1 | 0 | 979 | 180 | $0.0056 | 3% | $0.0000 |
| automation-engineer | standard | `anthropic/claude-sonnet-5-5` | 1 | 0 | 3,230 | 1,157 | $0.0270 | 14% | $0.0000 |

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
| test-designer | **DOWNGRADE CANDIDATE** | no rejected output and no rework on premium. Trial the standard tier (anthropic/claude-sonnet-5-5): $0.0682 less per run at these token counts. Measure it before changing the routing: `python -m qa_audit eval --agent test-designer --tier standard`. Keep the change only if the evaluation still passes and the gates do not get worse. |
| manual-executor | **KEEP** | cheapest tier, no rejected output, no rework |
| execution-checker | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0147 less per run at these token counts. Measure it before changing the routing: `python -m qa_audit eval --agent execution-checker --tier economy`. Keep the change only if the evaluation still passes and the gates do not get worse. |
| bug-analyst | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0038 less per run at these token counts. Measure it before changing the routing: `python -m qa_audit eval --agent bug-analyst --tier economy`. Keep the change only if the evaluation still passes and the gates do not get worse. |
| automation-engineer | **DOWNGRADE CANDIDATE** | no rejected output and no rework on standard. Trial the economy tier (anthropic/claude-haiku-5-5): $0.0180 less per run at these token counts. Measure it before changing the routing: `python -m qa_audit eval --agent automation-engineer --tier economy`. Keep the change only if the evaluation still passes and the gates do not get worse. |

A recommendation is a prompt for a trial, not a change. The routing file is a rule file: only a person edits it, and one clean run is not enough evidence to move a tier.

## Notes

- Token counts are estimates (4 characters per token): the offline stand-in reports no usage. With a real model the provider's own counts are used.
