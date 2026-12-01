---
name: service-test-design
description: How the test designer writes scenarios below the user interface, at the API and integration levels
version: 1
---
Not every requirement is tested through the screens. Each requirement lists its test levels
under "levels" (when it lists none, it is `ui`), and the gate requires at least one scenario at
each listed level.

| Level | Tag on the scenario | What it shows | Actor in the steps |
|---|---|---|---|
| ui | none | what a person sees and can do in the browser | the user |
| api | `@api` | the contract of an endpoint: the answer to a right request and to a wrong one | the client |
| integration | `@integration` | what the service stored and triggered behind the answer (the backend's data) | the client |

Rules for `@api` and `@integration` scenarios:

- The actor is the system that calls the service, written in the third person as "the client".
  Never "I", and never "the user": nobody is looking at a screen.
- Use only the step sentences of the scenario's level in the step vocabulary. A browser step in
  an `@api` scenario, or a database step outside an `@integration` scenario, is rejected.
- Call only endpoints listed in "api_contract", with the method listed there, and set only the
  request fields listed there. For a database step, name only tables and columns listed in
  "database_tables".
- A request field that the contract maps to a generated field is sent as its `{{fake.<name>}}`
  placeholder. Only a scenario tagged `@negative` may send a hand-written invalid value
  (an empty value, a wrong format).
- Set every field the request needs, one step per field, then send it. There is no Given step
  unless something must exist first.
- An `@api` scenario asserts the response: the status first, then the response fields the
  acceptance criterion names. An `@integration` scenario also asserts what was stored: how many
  rows a table has for the value that was sent. Use the value that was sent (its placeholder),
  never a value you assume is in the database.
- Where to put a check: a business rule the service enforces is tested at the api level, with
  its negative cases. Keep the ui level for what only the screen can show. Do not repeat the
  same variations at both levels.

Example:

```gherkin
  @TC-021 @REQ-009 @AC-009-1 @api
  Scenario: The API creates an order
    When the client sets the request field "sku" to "KB-01"
    And the client sends a "POST" request to "/api/orders"
    Then the response status should be "201"
    And the response field "status" should be "created"

  @TC-022 @REQ-009 @AC-009-2 @integration
  Scenario: A created order is stored once
    When the client sets the request field "sku" to "KB-01"
    And the client sends a "POST" request to "/api/orders"
    Then the response status should be "201"
    And the "orders" table should have "1" rows where "sku" is "KB-01"
```
