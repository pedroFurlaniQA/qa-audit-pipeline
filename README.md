# qa-audit-pipeline

A QA process run by agents and built to be audited. From a set of requirements it designs
Gherkin scenarios, executes them by hand in a real browser, has a second agent re-judge every
result blind, publishes a test report with defects, decides what may be automated, writes and
verifies the automated tests, and stops at a pull request package that only a human can approve.

Each agent has one job, can write in one place, and has its work checked by someone else.
Everything that happens is recorded in a hash-chained audit trail, so a run can be verified
afterwards: nothing edited, nothing removed, nothing added.

```mermaid
flowchart TD
    S([requirements + acceptance criteria]) --> D[1. test-designer<br/>writes Gherkin]
    D --> DG{design-gate<br/>lint + coverage}
    DG -- findings --> D
    DG -- approved --> E1[2. manual-executor<br/>TC-001]
    DG -- approved --> E2[2. manual-executor<br/>TC-002]
    DG -- approved --> E3[2. manual-executor<br/>TC-...]
    E1 --> C[3. execution-checker<br/>blind re-judgement from evidence]
    E2 --> C
    E3 --> C
    C --> R[4. test-reporter<br/>report, defects, coverage]
    R --> G{5. automation-gate<br/>policy per scenario}
    G -- eligible --> A[6. automation-engineer<br/>pytest + Playwright]
    A --> V{7. automation-verifier<br/>static review, then 3 runs}
    V -- findings --> A
    V -- verified --> P[8. pr-builder<br/>pull request package]
    G -- nothing eligible --> P
    P --> H([9. human reviewer<br/>approve or request changes])
    DG -. limit reached .-> B([BLOCKED])
    V -. limit reached .-> B
```

## The agents

| # | Actor | Decides by | Responsibility | Checked by |
|---|-------|-----------|----------------|------------|
| 1 | `test-designer` | LLM | Writes Gherkin scenarios from the requirements, with boundary values | `design-gate` |
|   | `design-gate` | rules | Lints the Gherkin; requires every acceptance criterion to be covered | |
| 2 | `manual-executor` | LLM | Executes one scenario step by step in a real browser, saving a screenshot and a page snapshot per step. One instance per scenario, in parallel | `execution-checker` |
| 3 | `execution-checker` | LLM | Re-judges every expected result from the evidence alone, without seeing the executor's verdict | |
| 4 | `test-reporter` | rules | Computes the test report, the defect reports and requirement coverage | human |
| 5 | `automation-gate` | rules | Decides per scenario whether automation may start, with a reason code | human |
| 6 | `automation-engineer` | LLM | Writes the automated tests from the actions that were really performed | `automation-verifier` |
| 7 | `automation-verifier` | rules | Statically reviews the generated code, then runs it three times in a row | |
| 8 | `pr-builder` | rules | Assembles the pull request description: results, traceability, open defects, checklist | human |
| 9 | `human-reviewer` | a person | Reviews the pull request and records the decision | |

Four agents use a model. The rest are deterministic on purpose: a report, a gate or a
verification that an auditor relies on should give the same answer for the same input, and
should not be able to state something the evidence does not support.

## What a run produces

```
runs/20261201-092750-a57a/
  00-intake/spec.yaml               the requirements this run was held against
  01-design/round-1/                feature.feature, review.json (gate verdict and findings)
  02-manual/TC-001/                 execution.json, step-01.png, step-01.txt, ... per step
  03-check/TC-001.json              the independent judgement of each expected result
  04-report/                        test-report.md, test-report.json, defects/DEF-001.md
  05-gate/decisions.json            automate or not, per scenario, with the reason
  06-automation/round-1/            test_scenarios.py (agent), conftest.py + pytest.ini (harness)
  07-verification/                  round-1.json, one JUnit XML per run
  08-pr/PR.md                       what the human reviews
  09-review/decision.json           the human decision
  audit.jsonl                       every event, hash-chained, with the SHA-256 of every file above
  summary.json
```

A real run is in [docs/sample-run](docs/sample-run): the [pull request](docs/sample-run/PR.md),
the [test report](docs/sample-run/test-report.md), the [defect](docs/sample-run/DEF-001.md) and the
[generated tests](docs/sample-run/test_scenarios.py).

## What happens when an agent gets it wrong

The bundled system under test has one seeded defect: the requirement says orders of 100.00 or
more ship free, the page charges shipping at exactly 100.00. On top of that, the offline mode
can make an agent misbehave. These are real runs:

| Situation | Control that catches it | Outcome |
|-----------|------------------------|---------|
| The product is wrong (seeded boundary defect) | Manual execution, confirmed by the blind check | `DEF-001` opened with evidence; TC-005 is held back from automation (`OPEN_DEFECT`) |
| Designer leaves an acceptance criterion untested (`--inject missing-coverage`) | Design gate, rule G011 | Round 1 rejected, designer revises with the findings, round 2 approved |
| Executor reports a failing check as passed (`--inject false-pass`) | Execution checker disagrees from the evidence | TC-005 becomes `DISPUTED`, goes to "needs human attention", is not automated |
| Engineer writes tests with no assertions (`--inject weak-test`) | Static review, rule A005, before anything is executed | Round 1 rejected without being run, round 2 verified |
| A revision limit is reached | Fail closed | Run ends `BLOCKED`; no later stage runs and the run cannot be approved |
| The model is unavailable or keeps returning invalid output | Output validation with bounded retries | Run ends `BLOCKED` with the reason in the audit trail |
| Someone edits a report or the audit trail afterwards | Hash chain and artifact hashes | `verify` lists what changed; `review` refuses to record a decision |

The full list of controls, where each one is enforced and which test proves it, is in
[docs/controls.md](docs/controls.md).

## Status

Verified, with 66 tests passing:

- the complete pipeline in offline mode: a real Chromium, real screenshots and snapshots, real
  pytest runs of the generated tests, and every situation in the table above
- every lint rule of the design gate and every rule of the static review
- the audit trail: tampering, deletion, unrecorded files, write permissions, write-once, redaction
- the human review: refused for agents, for blocked runs, for tampered runs and for a second decision

Not verified yet: the four LLM agents with a real model. Offline mode replaces them with
scripted stand-ins that follow fixed rules, so the runs above prove that the process, the
controls and the evidence chain work. They do not show how well a model designs scenarios,
judges a page or writes tests. The prompts and the output validation for that are in place and
have not been run against a provider.

## Quickstart

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
playwright install chromium
pytest
```

Run the pipeline without an API key:

```
python -m qa_audit run specs/tessera-store.yaml --offline
python -m qa_audit run specs/tessera-store.yaml --offline --inject false-pass --inject weak-test
```

Check a run and record the review (the run id is printed at the end of `run`):

```
python -m qa_audit verify runs/<run id>
python -m qa_audit review runs/<run id> --approve --reviewer "Your Name"
python -m qa_audit review runs/<run id> --request-changes --reviewer "Your Name" --comment "TC-002 should also check the field is cleared"
```

Run it with a model:

```
copy .env.example .env
python -m qa_audit run specs/tessera-store.yaml
```

Set `LLM_MODEL` to any LiteLLM model string and add the matching key. Set `REVIEW_MODEL` to a
different model to make the execution checker more independent from the executor.

## Design notes

- **Evidence over claims.** No stage trusts the previous agent's word. The checker judges the
  page snapshot, the verifier runs the code, the human reads the pull request.
- **Blind review.** The checker is not shown the executor's verdict, so agreeing is not the
  easy answer. Disagreement is a result of its own (`DISPUTED`), not something to average away.
- **Least privilege.** Every actor has a list of paths it may create, enforced in one place.
  The engineer cannot edit the test harness, the executor cannot write its own review, and no
  agent can write the human decision.
- **Secrets by reference.** Scenarios and generated tests use `{{placeholders}}`. The harness
  resolves them at the last moment; a test asserts the value never appears in a prompt or in
  the run directory.
- **Generated code is reviewed before it runs.** Imports are allow-listed and sleeps, skips,
  dynamic code and file access are rejected by AST analysis first.
- **Fail closed, with bounds.** Every loop has a limit. When a limit is hit the run stops as
  `BLOCKED` instead of continuing with unchecked work.
- **The last decision is a person's.** The pipeline ends at `AWAITING_HUMAN_REVIEW`. Approval
  is a separate command that first checks the run's integrity.

## Roadmap

- [x] Nine-stage pipeline in LangGraph with parallel execution and two bounded revision loops
- [x] Hash-chained audit trail, write permissions per actor, write-once artifacts, integrity check
- [x] Design gate, blind execution check, automation gate, static review and flake runs
- [x] Offline mode with failure injection, and a system under test with a seeded defect
- [ ] Measure the LLM agents with a real model: scenario quality, checker agreement rate, first-round pass rate of generated tests
- [ ] Open the pull request for real (branch, commit of the tests, `gh pr create` as draft) and read the decision back from the review
- [ ] Mutation check for generated tests: each test must fail when its expected result is broken
- [ ] Hosted systems under test (a `base_url` and an allowlist instead of a local directory)
- [ ] Sign the audit head, so the trail is protected against someone who can rewrite the whole file
# qa-audit-pipeline
# qa-audit-pipeline
# qa-audit-pipeline
# qa-audit-pipeline
# qa-audit-pipeline
