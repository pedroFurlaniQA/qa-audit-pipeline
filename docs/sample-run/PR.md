# test(e2e): automated regression tests for Tessera Store

## Summary

Adds 4 automated end-to-end tests for `Tessera Store`, generated from scenarios that passed manual execution and an independent check. Run `20261201-092750-a57a`.

## Files in this change

| File | Written by | Purpose |
|---|---|---|
| `06-automation/round-1/test_scenarios.py` | automation-engineer | The tests under review |
| `06-automation/round-1/conftest.py` | pipeline (fixed harness) | Fixtures: page, base_url, data |
| `06-automation/round-1/pytest.ini` | pipeline (fixed harness) | Strict markers |

## Manual test results

| Test case | Scenario | Result | Automation |
|---|---|---|---|
| TC-001 | Registered user logs in with valid credentials | **PASS** | automated |
| TC-002 | Login is rejected for a wrong password | **PASS** | automated |
| TC-003 | Adding a product updates the cart | **PASS** | automated |
| TC-004 | An order just below the threshold pays flat shipping | **PASS** | automated |
| TC-005 | An order of exactly the threshold ships free | **FAIL** | not automated (OPEN_DEFECT) |

Full report: `04-report/test-report.md`.

## Automation verification

Static review: clean. Suite executed 3 times in a row (round 1 of the engineer's work).

| Test | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| `test_tc_001_registered_user_logs_in_with_valid_credentials` | pass | pass | pass |
| `test_tc_002_login_is_rejected_for_a_wrong_password` | pass | pass | pass |
| `test_tc_003_adding_a_product_updates_the_cart` | pass | pass | pass |
| `test_tc_004_an_order_just_below_the_threshold_pays_flat_shipping` | pass | pass | pass |

## Not automated, and why

| Test case | Scenario | Reason | What unblocks it |
|---|---|---|---|
| TC-005 | An order of exactly the threshold ships free | OPEN_DEFECT | the scenario fails against the current build; automate once the defect is fixed |

## Open defects

| Defect | Severity | Requirement | Title |
|---|---|---|---|
| `04-report/defects/DEF-001.md` | High | REQ-003 | Shipping cost follows the free-shipping threshold: "An order of exactly the threshold ships free" fails |

## Traceability

| Requirement | Risk | Criterion | Test cases | Manual result | Automation |
|---|---|---|---|---|---|
| REQ-001 | high | AC-001-1 | TC-001 | PASS | automated |
| REQ-001 | high | AC-001-2 | TC-002 | PASS | automated |
| REQ-002 | medium | AC-002-1 | TC-003 | PASS | automated |
| REQ-003 | high | AC-003-1 | TC-004 | PASS | automated |
| REQ-003 | high | AC-003-2 | TC-005 | FAIL | not automated (OPEN_DEFECT) |

## Controls passed to get here

- Design gate approved the Gherkin in round 1: lint clean, every acceptance criterion covered.
- Every executed step has a screenshot and a page snapshot, hashed into the audit trail.
- Every expected result was re-judged blind by a second agent; only confirmed passes were automated.
- The generated tests passed the static review before any of them was executed.
- The suite passed 3 consecutive runs.
- No agent wrote outside its own area, and no artifact was overwritten.

## Integrity

Audit trail head when this package was built: `224d31471961249c4476b0d0bdbbd686420b0cd60365ac7e7959b8e10a082b8a`.

Verify that nothing changed since:

```
python -m qa_audit verify runs/20261201-092750-a57a
```

## Reviewer checklist

- [ ] The scenarios test the requirements, not just the current behaviour.
- [ ] Each automated test asserts the expected result of its scenario, nothing weaker.
- [ ] The open defects are real and correctly prioritised.
- [ ] The scenarios held back from automation have an owner.
- [ ] `verify` reports the run as intact.

## Decision

Recorded by a human, never by an agent:

```
python -m qa_audit review runs/20261201-092750-a57a --approve --reviewer "Your Name"
python -m qa_audit review runs/20261201-092750-a57a --request-changes --reviewer "Your Name" --comment "..."
```
