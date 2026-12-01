---
name: test-design-techniques
description: Which test design techniques to apply to a requirement, and how the gate checks them
version: 1
---
A scenario per acceptance criterion is the minimum, not the goal. Each requirement lists the
techniques the QA engineer requires for it under "techniques", and the gate checks that they
were applied.

Boundary value analysis (`boundary`):

- When a requirement declares "boundaries", each one names a field and three values: the limit
  itself (`value`), the closest value below it (`below`) and the closest value above it (`above`).
- Write one scenario for each of the three values, typing exactly that value into that field,
  and tag each of them @boundary. The expected result of each comes from the acceptance
  criteria: work out on which side of the limit the value falls.
- Defects cluster at the limit. Never replace the three values with one "typical" value.

Negative testing (`negative`):

- At least one scenario must show what happens when the user does the wrong thing: an invalid
  value, a missing value, a rejected credential. Tag it @negative.
- A negative scenario asserts the error the user sees and that the user was not let through.

Equivalence partitioning (`equivalence`):

- When several inputs must behave the same way, test one representative of each group, not
  every member. Tag those scenarios @equivalence.

Do not add a technique tag to a scenario that does not apply the technique: the gate checks the
typed values for @boundary, and a reviewer reads the rest.
