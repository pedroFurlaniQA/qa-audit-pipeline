# BUG-001: bug candidate, awaiting QA triage

**This is not a ticket yet.** A scenario failed and the failure was confirmed from the evidence. Whether it is
a bug is your decision. Look at the reproduction, compare expected and actual, then confirm or reject below.

| | |
|---|---|
| Scenario | TC-005: An order of exactly the threshold ships free |
| Test level | ui |
| Requirement | REQ-003: Shipping cost follows the free-shipping threshold (risk high) |
| Suggested severity | High, from the risk of the requirement |
| Reproduction | REPRODUCED |
| Run | 20261201-144542-e446 |

## 1. Watch

- Video of the reproduction: `05-bugs/BUG-001/reproduction.webm`
- Final screen of the reproduction: `05-bugs/BUG-001/evidence.png`
- Screen from the original execution: `02-manual/TC-005/step-04.png`

## 2. The scenario

Also in `05-bugs/BUG-001/scenario.feature`, ready to run on its own.

```gherkin
Feature: Tessera Store

  @TC-005 @REQ-003 @AC-003-2 @boundary
  Scenario: An order of exactly the threshold ships free
    Given the user is on the "shipping" page
    When the user types "100.00" into the "Order subtotal" field
    And the user clicks the "Calculate shipping" button
    Then the user should see "Shipping: free"
```

## 3. Expected

- **AC-003-2**: An order subtotal of exactly 100.00 ships free, shown as "Shipping free".

The step that failed: `Then the user should see "Shipping: free"`

## 4. Actual

- Original execution, executor: "Shipping: free" is not on the page; it shows "Shipping: $9.90"
- Original execution, independent checker: "Shipping: free" is not on the page; it shows "Shipping: $9.90"
- Reproduction, independent checker: "Shipping: free" is not on the page; it shows "Shipping: $9.90"

What the page showed in the reproduction:

```
URL: http://127.0.0.1:61580/shipping.html
Title: Shipping calculator - Tessera Store
Page text:
Shipping calculator

Orders of $100.00 or more ship free. Smaller orders pay a flat $9.90.

Order subtotal
 Calculate shipping

Shipping: $9.90

```

## 5. Reproduction

**Reproduced** from scratch with new test data.

1. Given the user is on the "shipping" page  
   `navigated to http://127.0.0.1:61580/shipping.html`
2. When the user types "100.00" into the "Order subtotal" field  
   `typed into ref 1`
3. And the user clicks the "Calculate shipping" button  
   `clicked ref 2`

## 6. Analyst's assessment

Written by a model. It is a hypothesis to help you decide, not a finding. Everything above this section is
computed from the execution and the evidence.

| | |
|---|---|
| Suggested title | Shipping cost follows the free-shipping threshold: "Shipping: free" is not on the page; it shows "Shipping: $9.90" |
| Classification | `PRODUCT_DEFECT` |
| Confidence | medium |

Following the scenario for AC-003-2, the expected result did not appear: "Shipping: free" is not on the page; it shows "Shipping: $9.90". The same happened again in a clean session with new data.

**Why:** The criterion says: "An order subtotal of exactly 100.00 ships free, shown as "Shipping free"." The scenario follows it and the page shows something else.

**To check before confirming:**
- Does the scenario expect exactly what the acceptance criterion says?
- Is this already a known issue or an intended change?

## 7. Steps to reproduce by hand

1. Given the user is on the "shipping" page
2. When the user types "100.00" into the "Order subtotal" field
3. And the user clicks the "Calculate shipping" button
4. Then the user should see "Shipping: free"

## 8. Decide

Confirm it is a bug (this creates the ticket):

```
python -m qa_audit triage runs/20261201-144542-e446 BUG-001 --confirm --qa "Your Name"
```

Reject it, saying why (`not-a-bug`, `test-error`, `requirement-unclear`, `environment` or `duplicate`):

```
python -m qa_audit triage runs/20261201-144542-e446 BUG-001 --reject --reason test-error --qa "Your Name" --comment "..."
```
