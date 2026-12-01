# test(e2e): automated regression tests for Tessera Store

## Summary

Adds 6 automated end-to-end tests for `Tessera Store`, generated from scenarios that passed manual execution and an independent check. Run `20261201-115140-f28f`.

## Files in this change

| File | Written by | Purpose |
|---|---|---|
| `07-automation/round-1/test_scenarios.py` | automation-engineer | The tests under review |
| `07-automation/round-1/conftest.py` | pipeline (fixed harness) | Fixtures: page, base_url, data |
| `07-automation/round-1/pytest.ini` | pipeline (fixed harness) | Strict markers |

## Manual test results

| Test case | Scenario | Result | Automation |
|---|---|---|---|
| TC-001 | Registered user logs in with valid credentials | **PASS** | automated |
| TC-002 | Login is rejected for a wrong password | **PASS** | automated |
| TC-003 | Adding a product updates the cart | **PASS** | automated |
| TC-004 | An order just below the threshold pays flat shipping | **PASS** | automated |
| TC-005 | An order of exactly the threshold ships free | **FAIL** | not automated (SUSPECTED_BUG) |
| TC-006 | A visitor creates a customer account | **PASS** | automated |
| TC-007 | An order just above the threshold ships free | **PASS** | automated |

Full report: `04-report/test-report.md`.

## Automation verification

Static review: clean. Suite executed 3 times in a row (round 1 of the engineer's work).

| Test | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| `test_tc_001_registered_user_logs_in_with_valid_credentials` | pass | pass | pass |
| `test_tc_002_login_is_rejected_for_a_wrong_password` | pass | pass | pass |
| `test_tc_003_adding_a_product_updates_the_cart` | pass | pass | pass |
| `test_tc_004_an_order_just_below_the_threshold_pays_flat_shipping` | pass | pass | pass |
| `test_tc_006_a_visitor_creates_a_customer_account` | pass | pass | pass |
| `test_tc_007_an_order_just_above_the_threshold_ships_free` | pass | pass | pass |

## Not automated, and why

| Test case | Scenario | Reason | What unblocks it |
|---|---|---|---|
| TC-005 | An order of exactly the threshold ships free | SUSPECTED_BUG | the scenario fails against the current build and is a bug candidate awaiting triage; automate once it is settled |

## Bug candidates awaiting QA triage

Not tickets yet. Each failed scenario was reproduced on video and packaged with a report and the scenario. A QA engineer confirms or rejects each one with `python -m qa_audit triage`; a confirmed candidate becomes a ticket. This pull request cannot be approved while a candidate is untriaged.

| Candidate | Scenario | Reproduction | Analyst's classification | Suggested severity | Package |
|---|---|---|---|---|---|
| BUG-001 | TC-005 | REPRODUCED | PRODUCT_DEFECT | High | `05-bugs/BUG-001/report.md` |

## Test data cleanup

| Table | Rows created by the run | Deleted | Rows before the run | Rows after cleanup |
|---|---|---|---|---|
| customers | 5 | 5 | 2 | 2 |
| email_outbox | 5 | 5 | 0 | 0 |

Verified by `cleanup-auditor` through a read-only connection: no row carrying the run tag `qaf4043a9d` is left in any table, and every table is back to its size before the run. The scenarios, evidence, report and automated tests stay in the run directory; the database keeps nothing from this run.

## Model usage and cost

46 model calls, $0.1924 of a $5.0000 budget. The same calls with every agent on the premium tier would have cost $1.1451: routing saved 83%. Spent on rework: $0.0000. Token counts are estimates in offline mode.

| Agent | Tier | Calls | Rejected | Cost | Recommendation |
|---|---|---|---|---|---|
| test-designer | premium | 1 | 0 | $0.0852 | DOWNGRADE CANDIDATE |
| manual-executor | economy | 33 | 0 | $0.0524 | KEEP |
| execution-checker | standard | 10 | 0 | $0.0220 | DOWNGRADE CANDIDATE |
| bug-analyst | standard | 1 | 0 | $0.0056 | DOWNGRADE CANDIDATE |
| automation-engineer | standard | 1 | 0 | $0.0270 | DOWNGRADE CANDIDATE |

Full breakdown and the basis of each recommendation: `10-cost/cost-report.md`.

## Setup gaps for the QA engineer

None. Every input of the system is in the field catalog or explicitly listed as not generated.

## Traceability

| Requirement | Risk | Criterion | Test cases | Manual result | Automation |
|---|---|---|---|---|---|
| REQ-001 | high | AC-001-1 | TC-001 | PASS | automated |
| REQ-001 | high | AC-001-2 | TC-002 | PASS | automated |
| REQ-002 | medium | AC-002-1 | TC-003 | PASS | automated |
| REQ-003 | high | AC-003-1 | TC-004 | PASS | automated |
| REQ-003 | high | AC-003-2 | TC-005 | FAIL | not automated (SUSPECTED_BUG) |
| REQ-003 | high | AC-003-3 | TC-007 | PASS | automated |
| REQ-004 | medium | AC-004-1 | TC-006 | PASS | automated |

## Controls passed to get here

- Design gate approved the Gherkin in round 1: lint clean, every acceptance criterion covered.
- Every executed step has a screenshot and a page snapshot, hashed into the audit trail.
- Every expected result was re-judged blind by a second agent; only confirmed passes were automated.
- The generated tests passed the static review before any of them was executed.
- The suite passed 3 consecutive runs.
- Mutation check: with each scenario's expected result removed from the page, 6 of 6 tests failed, as they must.
- Every scenario step is a sentence of the step vocabulary and names elements that exist in the UI inventory.
- No agent wrote outside its own area, and no artifact was overwritten.
- Generated field values came from the QA's field catalog, not from a model or a database.
- The test data created by the run was deleted and the database was verified clean.
- Every model call was metered against a budget of $5.0000.

## Integrity

Audit trail head when this package was built: `5cf98c89168166bcac533bd5e436741c2b49ee2bf7084f3facba5d96d8fdb01e`.

Verify that nothing changed since:

```
python -m qa_audit verify runs/20261201-115140-f28f
```

## Reviewer checklist

- [ ] The scenarios test the requirements, not just the current behaviour.
- [ ] Each automated test asserts the expected result of its scenario, nothing weaker.
- [ ] Every bug candidate has been triaged, and the confirmed ones have a ticket.
- [ ] The scenarios held back from automation have an owner.
- [ ] The setup gaps, if any, have been added to the field catalog or declared as not generated.
- [ ] The cost recommendations have an owner, or a reason to keep the current routing.
- [ ] `verify` reports the run as intact.

## Decision

Recorded by a human, never by an agent:

```
python -m qa_audit review runs/20261201-115140-f28f --approve --reviewer "Your Name"
python -m qa_audit review runs/20261201-115140-f28f --request-changes --reviewer "Your Name" --comment "..."
```
