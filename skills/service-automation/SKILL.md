---
name: service-automation
description: How the automation engineer writes tests for API and integration scenarios with the harness fixtures
version: 1
---
Each scenario you are given has a "level". A `ui` scenario becomes a Playwright test. An `api`
or `integration` scenario becomes a test that never opens a browser: it talks to the service
through the `api` fixture and, for integration, reads what was stored through the `db` fixture.
Both live in the same file and follow the same naming and marking rules.

The fixtures for the levels below the UI:

- `api`: one client per test. `api.set_field(name, value)` adds a field to the request body;
  `api.send(method, path)` sends it; afterwards `api.status` is the status code (an integer)
  and `api.field(name)` is a field of the JSON response as text, or `None` when it is absent.
  The base address is already configured: pass the path only, never a host.
- `db`: read-only. `db.count(table, column, value)` is the number of rows where the column
  equals the value. There is nothing else: a test cannot write to the database or clean it.
- `fake` and `data` work as in UI tests: `fake["customer_email"]` for `{{fake.customer_email}}`,
  `data["name"]` for `{{name}}`.

Rules:

- Do not import an HTTP or database library. The fixtures are the only way to reach the service.
- Every Then step becomes a plain `assert` on the exact expected value of that step:
  `assert api.status == 201`, `assert api.field("name") == fake["customer_name"]`,
  `assert db.count("customers", "email", fake["customer_email"]) == 1`.
- An assertion that would still pass if the service had not answered is rejected: the verifier
  withholds the response and the row count on purpose and requires your test to fail. Do not
  assert that a status "is not None" or that a count is "at least zero".
- Send the same values the scenario sends, in the same order, one statement per step.

Example:

```python
@pytest.mark.tc("TC-010")
@pytest.mark.req("REQ-005")
def test_tc_010_a_registered_customer_is_stored(api, db, fake):
    # When the client sets the request field "email" to "{{fake.customer_email}}"
    api.set_field("email", fake["customer_email"])
    # And the client sends a "POST" request to "/api/customers"
    api.send("POST", "/api/customers")
    # Then the response status should be "201"
    assert api.status == 201
    # And the "customers" table should have "1" rows where "email" is "{{fake.customer_email}}"
    assert db.count("customers", "email", fake["customer_email"]) == 1
```
