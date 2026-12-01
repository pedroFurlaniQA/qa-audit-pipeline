---
name: step-vocabulary
description: The exact sentences a scenario step may use, and what each one means in the browser and in code
version: 1
---
Every step of every scenario is one of the sentences below, word for word, with only the quoted
values changed. A step that is not one of these sentences is rejected by the design gate.

{{vocabulary}}

How to read them:

- A Given or When step is exactly one action of the user. Two actions are two steps.
- A Then step is exactly one observable result, with the expected value in double quotes, so it
  can be compared with the page character by character.
- `<page>` is a page name from the list you were given, never a URL.
- `<label>` and `<name>` are the visible label of a field and the visible name of a button or
  link, exactly as the user interface shows them.
- Steps are in the third person and about the user. Never "I", "my" or "we".
