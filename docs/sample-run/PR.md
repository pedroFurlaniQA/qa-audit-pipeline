# test: automated regression tests for Tessera Store

## Summary

Adds 9 automated tests for `Tessera Store`, generated from scenarios that passed manual execution and an independent check. Run `20261201-144542-e446`.

## Files in this change

| File | Written by | Purpose |
|---|---|---|
| `07-automation/round-1/test_scenarios.py` | automation-engineer | The tests under review |
| `07-automation/round-1/conftest.py` | pipeline (fixed harness) | Fixtures: page, api, db, base_url, data, fake |
| `07-automation/round-1/pytest.ini` | pipeline (fixed harness) | Strict markers |

## Manual test results

| Test case | Level | Scenario | Result | Automation |
|---|---|---|---|---|
| TC-001 | ui | Registered user logs in with valid credentials | **PASS** | automated |
| TC-002 | ui | Login is rejected for a wrong password | **PASS** | automated |
| TC-003 | ui | Adding a product updates the cart | **PASS** | automated |
| TC-004 | ui | An order just below the threshold pays flat shipping | **PASS** | automated |
| TC-005 | ui | An order of exactly the threshold ships free | **FAIL** | not automated (SUSPECTED_BUG) |
| TC-006 | ui | A visitor creates a customer account | **PASS** | automated |
| TC-007 | ui | An order just above the threshold ships free | **PASS** | automated |
| TC-008 | api | The API registers a customer | **PASS** | automated |
| TC-009 | api | The API rejects a customer without a phone | **PASS** | automated |
| TC-010 | integration | A customer registered through the API is stored and welcomed | **PASS** | automated |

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
| `test_tc_008_the_api_registers_a_customer` | pass | pass | pass |
| `test_tc_009_the_api_rejects_a_customer_without_a_phone` | pass | pass | pass |
| `test_tc_010_a_customer_registered_through_the_api_is_stored_and_welcomed` | pass | pass | pass |

## Not automated, and why

| Test case | Scenario | Reason | What unblocks it |
|---|---|---|---|
| TC-005 | An order of exactly the threshold ships free | SUSPECTED_BUG | the scenario fails against the current build and is a bug candidate awaiting triage; automate once it is settled |

## Bug candidates awaiting QA triage

Not tickets yet. Each failed scenario was reproduced on video and packaged with a report and the scenario. A QA engineer confirms or rejects each one with `python -m qa_audit triage`; a confirmed candidate becomes a ticket. This pull request cannot be approved while a candidate is untriaged.

| Candidate | Scenario | Reproduction | Analyst's classification | Suggested severity | Package |
|---|---|---|---|---|---|
| BUG-001 | TC-005 | REPRODUCED | PRODUCT_DEFECT | High | `05-bugs/BUG-001/report.md` |

## Standards applied

The rules of the knowledge base that were retrieved for the agents in this run, where each one comes from, and the gate rule that fails a run when it is ignored. A card without a gate rule is guidance only.

| Card | Source | Section | Given to | Enforced by |
|---|---|---|---|---|
| DOC-tessera-store-business-rules-001 | tessera-store-business-rules.md | Tessera Store: business rules | bug-analyst, test-designer | guidance only |
| DOC-tessera-store-business-rules-002 | tessera-store-business-rules.md | Free shipping threshold | test-designer | guidance only |
| DOC-tessera-store-business-rules-003 | tessera-store-business-rules.md | Login and failed attempts | bug-analyst, test-designer | guidance only |
| DOC-tessera-store-business-rules-004 | tessera-store-business-rules.md | Customer registration and the welcome email | test-designer | guidance only |
| DOC-tessera-store-business-rules-005 | tessera-store-business-rules.md | Cart counter wording | test-designer | guidance only |
| KB-25010-MAINTAINABILITY | ISO-25010 | Maintainability | automation-engineer | C001, C002, C003, C004, C005, C006 |
| KB-29119-INCIDENT | ISO-29119-3 | 8.11 | bug-analyst | guidance only |
| KB-CC-FIRST | CLEAN-CODE | Chapter 9, Unit Tests | automation-engineer | A003, A005, A010 |
| KB-CTFL-BOUNDARY | ISTQB-CTFL | 4.2.2 | test-designer | G016, G017 |
| KB-CTFL-DEFECT-REPORT | ISTQB-CTFL | 5.5 | bug-analyst | guidance only |
| KB-CTFL-EARLY | ISTQB-CTFL | 2.1.5 | test-designer | guidance only |
| KB-CTFL-ERROR-GUESSING | ISTQB-CTFL | 4.4.1 | test-designer | G017, G021 |
| KB-CTFL-LEVELS | ISTQB-CTFL | 2.2.1 | test-designer | G018, G019, G020 |
| KB-CTFL-PRIORITISATION | ISTQB-CTFL | 5.1.5 | test-designer | guidance only |
| KB-CTFL-PYRAMID | ISTQB-CTFL | 5.1.6 | test-designer | G018 |
| KB-CTFL-RISK | ISTQB-CTFL | 5.2.3 | test-designer | G021 |
| KB-PW-LOCATORS | PLAYWRIGHT-DOCS | Best Practices | automation-engineer | C006, A003 |
| KB-TAE-API | ISTQB-TAE | 5.1.3 | automation-engineer | A005, A011 |

13 of these cards have not been signed off by a person (`reviewed_by` is empty): compare them with the section they cite. The knowledge base as used is in `00-intake/knowledge.json`.

## Test data cleanup

| Table | Rows created by the run | Deleted | Rows before the run | Rows after cleanup |
|---|---|---|---|---|
| customers | 15 | 15 | 2 | 2 |
| email_outbox | 15 | 15 | 0 | 0 |

Verified by `cleanup-auditor` through a read-only connection: no row carrying the run tag `qa7fd591d2` is left in any table, and every table is back to its size before the run. The scenarios, evidence, report and automated tests stay in the run directory; the database keeps nothing from this run.

## Model usage and cost

53 model calls, $0.3487 of a $5.0000 budget. The same calls with every agent on the premium tier would have cost $1.6336: routing saved 79%. Spent on rework: $0.0000. Token counts are estimates in offline mode.

| Agent | Tier | Calls | Rejected | Cost | Recommendation |
|---|---|---|---|---|---|
| test-designer | premium | 1 | 0 | $0.1735 | DOWNGRADE CANDIDATE |
| manual-executor | economy | 33 | 0 | $0.0584 | KEEP |
| execution-checker | standard | 17 | 0 | $0.0585 | DOWNGRADE CANDIDATE |
| bug-analyst | standard | 1 | 0 | $0.0100 | DOWNGRADE CANDIDATE |
| automation-engineer | standard | 1 | 0 | $0.0483 | DOWNGRADE CANDIDATE |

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
| REQ-005 | high | AC-005-1 | TC-008 | PASS | automated |
| REQ-005 | high | AC-005-2 | TC-009 | PASS | automated |
| REQ-005 | high | AC-005-3 | TC-010 | PASS | automated |

## Controls passed to get here

- Design gate approved the Gherkin in round 1: lint clean, every acceptance criterion covered.
- Test levels covered: api, integration, ui. Every level a requirement declares has a scenario.
- Every executed step has its evidence (page snapshot and screenshot, or the HTTP exchange or database query), hashed into the audit trail.
- Every expected result was re-judged blind by a second agent; only confirmed passes were automated.
- The generated tests passed the static review, clean code rules included, before any of them was executed.
- The suite passed 3 consecutive runs.
- Mutation check: with each scenario's expected result removed from the page, 9 of 9 tests failed, as they must (below the UI, the response itself is withheld).
- Every scenario step is a sentence of the step vocabulary and names elements that exist in the UI inventory.
- The design gate applied 0 guardrails added by the QA from earlier mistakes.
- No agent wrote outside its own area, and no artifact was overwritten.
- Generated field values came from the QA's field catalog, not from a model or a database.
- The test data created by the run was deleted and the database was verified clean.
- Every model call was metered against a budget of $5.0000.

## Integrity

Audit trail head when this package was built: `75f8a96d5b2f1f22751f31184b32aad4ca91a7ede32d328915c001ebcbe0a9b5`.

Verify that nothing changed since:

```
python -m qa_audit verify runs/20261201-144542-e446
```

## Reviewer checklist

- [ ] The scenarios test the requirements, not just the current behaviour.
- [ ] Each automated test asserts the expected result of its scenario, nothing weaker.
- [ ] Every bug candidate has been triaged, and the confirmed ones have a ticket.
- [ ] The scenarios held back from automation have an owner.
- [ ] The setup gaps, if any, have been added to the field catalog or declared as not generated.
- [ ] The cost recommendations have an owner, or a reason to keep the current routing.
- [ ] The rule cards applied in this run have been compared with the documents they cite.
- [ ] `verify` reports the run as intact.

## Decision

Recorded by a human, never by an agent:

```
python -m qa_audit review runs/20261201-144542-e446 --approve --reviewer "Your Name"
python -m qa_audit review runs/20261201-144542-e446 --request-changes --reviewer "Your Name" --comment "..."
```
