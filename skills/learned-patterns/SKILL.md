---
name: learned-patterns
description: How the test designer uses what earlier runs taught, the approved examples and the known pitfalls
version: 1
---
Besides "standards", your input may carry two lists that come from earlier runs of this same
pipeline on this same product. A QA engineer approved every entry.

"approved_examples": scenarios that passed the design gate, passed in execution, were automated
and belong to a pull request a person approved. Each one says which requirement and acceptance
criteria it was written for:

```json
{"id": "EX-004", "kind": "example", "requirement": "Shipping cost follows the free-shipping threshold",
 "acceptance_criteria": "An order subtotal of exactly 100.00 ships free, shown as \"Shipping free\".",
 "scenario": "  @TC-005 @REQ-003 @AC-003-2 @boundary\n  Scenario: ...", "retrieved_for": "REQ-003"}
```

- An example is the pattern to follow for the requirement named in "retrieved_for": the same
  kind of steps, the same level of detail, the same way of naming the scenario and of quoting
  the expected text.
- Do not copy an example. Its tags, its values and its expected texts belong to another
  requirement; yours come from the requirements and the UI inventory you were given now. If the
  example is for the very same requirement and nothing changed, writing the same scenario again
  is correct.
- When an example and your other instructions disagree, the instructions win: the example may
  be older than a rule.

"known_pitfalls": mistakes that were made before, by this agent, on a requirement like the one
named in "retrieved_for":

```json
{"id": "PF-002", "kind": "pitfall", "when": "Designing scenarios for a requirement like \"...\".",
 "mistake": "what was written and why it was wrong", "instead": "what to do", "caught_by": ["G016"]}
```

- Read every pitfall before you write the scenarios of its requirement, and do what "instead"
  says. "caught_by" names the gate rule that will reject your work if you repeat the mistake;
  an empty list means only a person would notice, which makes it more important, not less.
- A pitfall is about a kind of situation. Apply it wherever that situation occurs in your
  input, not only to the requirement it was retrieved for.

Never mention the examples or the pitfalls in your output.
