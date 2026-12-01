# Shipping cost follows the free-shipping threshold: "Shipping: free" is not on the page; it shows "Shipping: $9.90"

| | |
|---|---|
| Ticket for | BUG-001, confirmed as a bug by Sample QA |
| Type | Bug |
| Severity | High |
| Requirement | REQ-003 / AC-003-2 |
| Found by | TC-005: An order of exactly the threshold ships free |
| Reproduction | REPRODUCED |
| Labels | bug, severity-high, REQ-003 |

## Summary

Following the scenario for AC-003-2, the expected result did not appear: "Shipping: free" is not on the page; it shows "Shipping: $9.90". The same happened again in a clean session with new data.

## Steps to reproduce

1. Given the user is on the "shipping" page
2. When the user types "100.00" into the "Order subtotal" field
3. And the user clicks the "Calculate shipping" button
4. Then the user should see "Shipping: free"

## Expected

Then the user should see "Shipping: free"

## Actual

"Shipping: free" is not on the page; it shows "Shipping: $9.90"

## Evidence

- Video: `runs/20261201-115140-f28f/05-bugs/BUG-001/reproduction.webm`
- Screenshot: `runs/20261201-115140-f28f/05-bugs/BUG-001/evidence.png`
- Scenario, runnable on its own: `runs/20261201-115140-f28f/05-bugs/BUG-001/scenario.feature`
- Full triage package: `runs/20261201-115140-f28f/05-bugs/BUG-001/report.md`

## Triage note

Boundary value: the threshold itself should ship free.
