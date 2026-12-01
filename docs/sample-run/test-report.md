# Test report: Tessera Store

Run `20261201-144542-e446`. Spec `tessera-store.yaml`. Scenarios designed in round 1; UI scenarios executed by hand in a real browser, API and integration scenarios over HTTP; each expected result re-judged blind by an independent checker.

## Summary

| Scenarios | PASS | FAIL | DISPUTED | BLOCKED | INVALID EVIDENCE | Bug candidates |
|---|---|---|---|---|---|---|
| 10 | 9 | 1 | 0 | 0 | 0 | 1 |

## Results

| Test case | Level | Scenario | Requirement | Criteria | Executor | Independent check | Result | Bug candidate |
|---|---|---|---|---|---|---|---|---|
| TC-001 | ui | Registered user logs in with valid credentials | REQ-001 | AC-001-1 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-002 | ui | Login is rejected for a wrong password | REQ-001 | AC-001-2 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-003 | ui | Adding a product updates the cart | REQ-002 | AC-002-1 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-004 | ui | An order just below the threshold pays flat shipping | REQ-003 | AC-003-1 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-005 | ui | An order of exactly the threshold ships free | REQ-003 | AC-003-2 | failed | CONFIRMED_FAIL | **FAIL** | BUG-001 |
| TC-006 | ui | A visitor creates a customer account | REQ-004 | AC-004-1 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-007 | ui | An order just above the threshold ships free | REQ-003 | AC-003-3 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-008 | api | The API registers a customer | REQ-005 | AC-005-1 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-009 | api | The API rejects a customer without a phone | REQ-005 | AC-005-2 | passed | CONFIRMED_PASS | **PASS** |  |
| TC-010 | integration | A customer registered through the API is stored and welcomed | REQ-005 | AC-005-3 | passed | CONFIRMED_PASS | **PASS** |  |

## Bug candidates

A failed scenario is a suspicion, not a ticket. Each one is reproduced (on video at the UI level, as an HTTP transcript below it) and packaged for a QA engineer to confirm or reject.

| Candidate | Suggested severity | Requirement | Title | Package for triage |
|---|---|---|---|---|
| BUG-001 | High | REQ-003 | Shipping cost follows the free-shipping threshold: "An order of exactly the threshold ships free" fails | `05-bugs/BUG-001/report.md` |

## Needs human attention

Nothing disputed, blocked or missing evidence.

## Requirement coverage

| Requirement | Risk | Criterion | Test cases | Result |
|---|---|---|---|---|
| REQ-001 | high | AC-001-1 | TC-001 | PASS |
| REQ-001 | high | AC-001-2 | TC-002 | PASS |
| REQ-002 | medium | AC-002-1 | TC-003 | PASS |
| REQ-003 | high | AC-003-1 | TC-004 | PASS |
| REQ-003 | high | AC-003-2 | TC-005 | FAIL |
| REQ-003 | high | AC-003-3 | TC-007 | PASS |
| REQ-004 | medium | AC-004-1 | TC-006 | PASS |
| REQ-005 | high | AC-005-1 | TC-008 | PASS |
| REQ-005 | high | AC-005-2 | TC-009 | PASS |
| REQ-005 | high | AC-005-3 | TC-010 | PASS |

## Evidence

Per step, under `02-manual/<test case>/`: `step-NN.txt` (the page snapshot, or the HTTP exchange or database query of a service step) and, for UI steps, `step-NN.png` (screenshot). Independent judgements are in `03-check/<test case>.json`. Every file's SHA-256 is in `audit.jsonl`.
