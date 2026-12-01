"""The catalog of every rule a gate can raise: id -> what it demands.

One place, so the gates, the knowledge base (which names the rules that enforce a standard)
and the documentation cannot disagree about what a rule id means.
"""

# Design gate: the Gherkin written by the test-designer.
DESIGN_RULES = {
    "G000": "the feature file is Gherkin the pipeline can execute",
    "G001": "the feature has scenarios",
    "G002": "every scenario has exactly one unique test case tag (@TC-001)",
    "G003": "every scenario has a unique name",
    "G004": "every scenario is traced to a requirement and at least one acceptance criterion",
    "G005": "every acceptance criterion tag exists and belongs to the tagged requirement",
    "G006": "steps go Given, When, Then, with at least one When and one Then",
    "G007": "a scenario has at most 12 steps",
    "G008": "every Then step has a quoted expected value",
    "G009": "no secret value is written in a step",
    "G010": "every placeholder is defined in the test data or the field catalog",
    "G011": "every acceptance criterion is covered by a scenario",
    "G012": "a generated field is filled with its {{fake.<name>}} placeholder",
    "G013": "steps are written in the third person, never in the first",
    "G014": "every step is a sentence of the step vocabulary",
    "G015": "steps name only pages, fields, buttons and links that exist in the user interface",
    "G016": "a declared boundary has scenarios below, at and above it",
    "G017": "a technique the requirement demands has a scenario tagged with it",
    "G018": "a scenario has one test level and uses only the steps of that level",
    "G019": "every test level a requirement declares has a scenario",
    "G020": "service steps name only endpoints, request fields, tables and columns that exist",
    "G021": "a high-risk requirement is tested beyond the happy path",
}

# Automation verifier: the test code written by the automation-engineer.
CODE_RULES = {
    "A001": "the file is valid Python",
    "A002": "only the allowed modules are imported",
    "A003": "no sleeps, skips, dynamic code or file access",
    "A004": "every test is named after its test case and marked with it and its requirement",
    "A005": "every test asserts something",
    "A006": "every approved scenario has exactly one test",
    "A007": "no hardcoded URL",
    "A008": "no secret value in the code",
    "A009": "the suite runs to completion",
    "A010": "every test passes on every consecutive run",
    "A011": "every test fails when the expected result of its scenario is taken away",
    "C001": "a test is short enough to read at once",
    "C002": "a test is linear: no branches, loops or exception handling",
    "C003": "no debugging leftovers",
    "C004": "no unused import and no unused fixture",
    "C005": "no two tests with the same body",
    "C006": "elements are located the way a user finds them, not by page structure",
}

ALL_RULES = DESIGN_RULES | CODE_RULES
