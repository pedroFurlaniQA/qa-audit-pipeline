---
name: test-data-placeholders
description: How test data is referenced by placeholder and never written as a value
version: 1
---
Test data never appears as a value in a scenario, an action or a test. It is referenced by a
placeholder, and the harness fills in the value at the last moment.

- `{{name}}` is an entry of the test data file, for example `{{standard_password}}`. Some are
  secrets: you are never shown their values, and you never need them.
- `{{fake.name}}` is a generated field from the field catalog, for example
  `{{fake.customer_email}}`. A new value is generated for every scenario, and the same
  placeholder gives the same value within one scenario.

Rules:

- Copy a placeholder exactly as you received it, braces included. Never replace it with a value
  of your own, and never ask for the value.
- Never invent personal data (names, emails, phone numbers, documents) and never use real data.
  When a field has a `{{fake.…}}` placeholder, that placeholder is the only thing typed into it.
- To check that a generated value is shown later, repeat the same placeholder inside the quoted
  text: `Then the user should see "Account created for {{fake.customer_name}}"`.
- In automated tests `{{name}}` is `data["name"]` and `{{fake.name}}` is `fake["name"]`. Inside
  a longer text use an f-string: `f"Account created for {fake['customer_name']}"`.
- Values the scenario itself chooses, such as a boundary value or a deliberately wrong password,
  are written literally.
