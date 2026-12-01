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

## Before the first run: what the QA sets up

The agents execute the process; they do not define it. Every rule an agent is held to, every
piece of data it may use and every decision about what counts as done is written by the QA
engineer before a run starts. If that setup is weak, the agents will produce weak work that
still passes the gates, so this is where most of the QA's effort goes.

```mermaid
flowchart LR
    subgraph QA["Owned by the QA engineer, versioned in the repo"]
        direction TB
        R1[Requirements and<br/>acceptance criteria]
        R2[Test data and<br/>secrets list]
        R3[Step vocabulary]
        R4[Design gate rules]
        R5[Automation entry policy]
        R6[Static review rules<br/>and test harness]
        R7[Roles and permissions]
        R8[Bounds and models]
    end
    subgraph RUN["Executed by the pipeline"]
        direction TB
        AG[Agents produce work]
        GT[Gates and reviews<br/>check it against the rules]
        AU[Audit trail records<br/>which rules were used]
    end
    QA --> RUN
    RUN --> HR([Human reviewer<br/>signs off])
```

| # | What the QA defines | Where | Read by | Validated by |
|---|---------------------|-------|---------|--------------|
| 1 | Requirements, acceptance criteria, risk, system under test | `specs/<feature>.yaml` | every stage | `spec.load_spec`, refuses to start on a malformed spec |
| 2 | Test data and which entries are secret | `specs/<feature>.testdata.yaml` | harness only, never a model | `spec.load_spec`, design gate G009/G010, static review A008 |
| 3 | Step vocabulary: the sentences a scenario may use | prompt in `stages/design.py` | designer, executor, engineer | design gate G006/G008 |
| 4 | Design gate rules | `gherkin.py` (`lint`, `MAX_STEPS`) | design gate | `tests/test_gherkin.py` |
| 5 | Automation entry policy | `stages/gate.py` (`REASONS`, `decide`) | automation gate | `tests/test_verifier.py` |
| 6 | Static review rules and the test harness | `stages/verify.py`, `stages/automation.py` | verifier, pytest | `tests/test_verifier.py` |
| 7 | Roles, write permissions, who reviews whom | `agents.py` | artifact store, audit log | `tests/test_audit.py` |
| 8 | Loop limits, flake runs, parallelism, models | `.env` | every stage | recorded in the first audit event |
| 9 | A known-good scenario set for a dry run (optional) | `specs/<feature>.offline.feature` | offline mode | the dry run itself |

### 1. Requirements and acceptance criteria

The spec is the contract the whole run is held against. The pipeline copies it into
`00-intake/` and records its SHA-256 in the first audit event, so a report can always be traced
back to the exact requirements it was tested against.

```yaml
feature: Tessera Store
system_under_test:
  site: ../sut                 # served on a local port for the run
  pages:                       # the only places an agent may navigate to, by name
    login: /login.html
    shipping: /shipping.html
test_data: tessera-store.testdata.yaml

requirements:
  - id: REQ-003
    title: Shipping cost follows the free-shipping threshold
    risk: high                 # becomes the severity of any defect against it
    acceptance_criteria:
      - id: AC-003-2
        text: An order subtotal of exactly 100.00 ships free, shown as "Shipping free".
```

The QA's obligations here:

- **Write criteria that can be observed.** "Shows `Shipping free`" can be checked on a page;
  "shipping works correctly" cannot. The checker can only confirm what the criterion lets it see.
- **Name the boundaries.** The seeded defect in this repo is only found because AC-003-2 says
  *exactly 100.00*. Agents test what the criteria imply; they do not invent business rules.
- **Assign risk honestly.** `high`, `medium` or `low` sets the severity of every defect raised
  against the requirement, and is what a reviewer sorts the open defects by.
- **List the pages.** Navigation is by page name only, so an agent cannot be steered to a URL
  the QA did not list. The first page in the list is where every execution starts.

`load_spec` refuses to start a run if an id is missing or duplicated, a requirement has no
criteria, a risk is not one of the three values, or the site directory does not exist.

### 2. Test data and secrets

```yaml
data:
  standard_username: demo
  standard_password: demo-password
secrets:
  - standard_password
```

Scenarios and generated tests never contain values, only placeholders such as
`{{standard_password}}`. The harness resolves them at the moment of typing, so:

- the value never appears in a prompt (asserted by a test that spies on every model call);
- every value listed under `secrets` is replaced by its placeholder in the audit trail and in
  every artifact, including page snapshots;
- the browser never reports what was typed into a password field.

The QA decides what is secret. Anything that would be a problem in a screenshot posted to a
ticket belongs in `secrets`. Use dedicated test accounts; this file is not a vault.

### 3. The step vocabulary

Every step a scenario may contain is one of these sentences. They are the contract between the
designer (who writes them), the executor (who performs them) and the engineer (who turns them
into code), and they are written into the designer's prompt in `stages/design.py`.

| Kind | Sentence | Becomes in the automated test |
|------|----------|-------------------------------|
| Given / When | `I am on the "<page name>" page` | `page.goto(f"{base_url}/...")` |
| Given / When | `I type "<text>" into the "<field label>" field` | `page.get_by_label(...).fill(...)` |
| Given / When | `I click the "<visible name>" button` (or link) | `page.get_by_role(...).click()` |
| Then | `I should see "<text>"` | `expect(page.get_by_text(...)).to_be_visible()` |
| Then | `I should not see "<text>"` | `expect(...).not_to_be_visible()` |
| Then | `the URL should contain "<text>"` | `expect(page).to_have_url(re.compile(...))` |

A small vocabulary is deliberate: every step stays executable by hand and by code, and every
Then step carries a quoted value that the checker and the assertion can compare exactly. To
add a sentence, add it to the designer prompt, to the executor prompt in `stages/manual.py`,
and to the offline stand-in in `offline.py`, then add a scenario that uses it.

### 4. Design gate rules

The gate decides whether the Gherkin is good enough to execute. Each finding goes back to the
designer as feedback for the next round.

| Rule | The scenario set is rejected when |
|------|-----------------------------------|
| G000 | The file is not valid Gherkin, or uses something unsupported (Outline, Background, tables) |
| G001 | The feature has no scenarios |
| G002 | A scenario has no `@TC-NNN` tag, more than one, or reuses an id |
| G003 | Two scenarios have the same name |
| G004 | A scenario has no `@REQ-` / `@AC-` tags, or tags a requirement that does not exist |
| G005 | An `@AC-` tag does not exist, or belongs to a requirement not tagged on the scenario |
| G006 | Steps are missing a When or a Then, or go back (a When after a Then) |
| G007 | A scenario has more than `MAX_STEPS` (12) steps |
| G008 | A Then step has no quoted expected value, so nothing can be compared |
| G009 | A step contains a secret value instead of its placeholder |
| G010 | A step uses a placeholder that is not in the test data |
| G011 | An acceptance criterion is not covered by any scenario |

To add a rule: add a check to `gherkin.lint` with a new id, and add a case to the
parametrised test in `tests/test_gherkin.py` that breaks only that rule. A rule without a test
that proves it fires is not a control.

### 5. Automation entry policy

Not everything that was tested should be automated. The QA writes the policy; the gate applies
it the same way every time and records a reason code for every scenario.

| Reason | Automated | Meaning | What unblocks it |
|--------|-----------|---------|------------------|
| `ELIGIBLE` | yes | Passed manually, confirmed by the independent check | |
| `OPEN_DEFECT` | no | Fails against the current build | Fix the defect and rerun |
| `DISPUTED_RESULT` | no | Executor and checker disagree | A human settles the result |
| `EXECUTION_BLOCKED` | no | The execution did not complete | Fix the environment or the scenario |
| `INVALID_EVIDENCE` | no | Evidence is missing | Rerun |
| `MANUAL_ONLY` | no | The scenario is tagged `@manual` | Stays a manual test by decision |

Tag a scenario `@manual` when it needs human judgement (visual layout, copy tone, a flow that
touches a real third party). To change the policy, edit `REASONS` and `decide` in
`stages/gate.py` and the parametrised test in `tests/test_verifier.py`.

### 6. Static review rules and the test harness

Generated code is reviewed before it is executed, and the files around it are not the agent's.

| Rule | Generated tests are rejected when |
|------|-----------------------------------|
| A001 | The file is not valid Python |
| A002 | It imports anything other than `re`, `pytest` and `playwright.sync_api` (`ALLOWED_IMPORTS`) |
| A003 | It sleeps, skips, xfails, or uses `eval`, `exec`, `open`, `__import__`, `getattr` (`FORBIDDEN_CALLS`) |
| A004 | A test is not named `test_tc_NNN_...` or lacks its `tc` / `req` markers |
| A005 | A test has no `expect(...)` assertion |
| A006 | An approved scenario has no test, or a test covers something not approved |
| A007 | It hardcodes a URL instead of using `base_url` |
| A008 | It contains a secret value |
| A009 | The suite could not be run to completion |
| A010 | A test fails or is flaky over `FLAKE_RUNS` consecutive runs |

The harness the tests run in is written by the pipeline, not by the engineer agent:
`conftest.py` provides the `page`, `base_url` and `data` fixtures and `pytest.ini` turns on
strict markers. Both live in `stages/automation.py`. If the team's suite needs a new fixture
(an authenticated session, an API client for setup), the QA adds it there and, if it needs a
new import, to `ALLOWED_IMPORTS`. The agent can only use what the QA provided.

### 7. Roles and permissions

`agents.py` is the org chart of the run. For every actor it says what kind it is (model, rules,
human), what it is responsible for, which paths it may create, and whose work it reviews.

```python
Agent("execution-checker", "llm",
      "Re-judges every expected result from the evidence, blind to the executor's verdict",
      writes=("03-check/*",), reviews="manual-executor"),
```

The artifact store refuses any write outside those paths and logs the attempt as
`guardrail.write_denied`. `tests/test_audit.py` asserts the separation of duties: every agent
that produces work is reviewed by a different actor, and only `human-reviewer` can write the
final decision. Adding an agent means giving it the narrowest `writes` that works and a reviewer.

### 8. Bounds and models

| Setting | Default | Why the QA sets it |
|---------|---------|--------------------|
| `LLM_MODEL` | `anthropic/claude-sonnet-5-5` | Model for the agents that produce work |
| `REVIEW_MODEL` | same as `LLM_MODEL` | Model for the agents that review; a different model makes the review more independent |
| `MAX_DESIGN_ROUNDS` | 2 | Revisions the designer gets before the run is `BLOCKED` |
| `MAX_AUTOMATION_ROUNDS` | 2 | Revisions the engineer gets before the run is `BLOCKED` |
| `MAX_OUTPUT_ATTEMPTS` | 2 | Retries per model call when the reply is invalid |
| `FLAKE_RUNS` | 3 | Consecutive passes required from the generated suite |
| `MAX_PARALLEL` | 3 | Scenarios executed at the same time |
| `CALL_TIMEOUT` | 60 | Seconds before a model call counts as failed |

All of them are written into the `run.started` event, so an auditor can see under which limits
a run was approved.

### 9. Dry run before spending tokens

Before pointing a model at a new spec, the QA can write a known-good feature file next to it
(`<feature>.offline.feature`) and run the pipeline offline. That checks the spec, the test
data, the pages and the harness end to end without a model, and running it with `--inject`
proves the controls fire on this setup too.

### Setup checklist

- [ ] Every requirement has an id, a title, a risk and at least one acceptance criterion
- [ ] Every acceptance criterion states an observable result, with the exact text where there is one
- [ ] Boundaries and error cases are written as criteria, not left for the agents to guess
- [ ] Every page an agent needs is listed under `pages`, and nothing else
- [ ] Test data uses dedicated test accounts; every sensitive value is listed under `secrets`
- [ ] Scenarios that need human judgement are planned as `@manual`
- [ ] Gate rules, automation policy and static review rules have been read and agreed by the team
- [ ] Any new fixture or import the tests need has been added to the harness by a person
- [ ] Bounds and models are set in `.env`; `REVIEW_MODEL` differs from `LLM_MODEL` if possible
- [ ] An offline dry run passes, and the `--inject` runs show each control firing

### Who does what

| Activity | QA engineer | Agents | Human reviewer |
|----------|:-----------:|:------:|:--------------:|
| Write requirements, criteria, risk and test data | owns | | consulted |
| Define gate rules, automation policy, review rules, harness | owns | | consulted |
| Write scenarios, execute, check, write tests | monitors | do | |
| Compute report, gate decisions, verification, PR package | monitors | do (rules) | |
| Triage defects and settle disputed results | owns | | consulted |
| Approve or request changes on the pull request | | never | owns |
| Change a rule after a run, and rerun | owns | | informed |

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

## How the guardrails work

No single guardrail is trusted to stop everything. They are layered, so a mistake that gets
past one is caught by the next, and every layer leaves a record.

```mermaid
flowchart TD
    M[Model reply] --> L1{1. Output validation<br/>schema, bounded retries}
    L1 -- invalid after N attempts --> BL([BLOCKED])
    L1 -- valid --> L2{2. Containment<br/>pages by name, network allowlist,<br/>secrets by reference}
    L2 --> L3{3. Least privilege<br/>own paths only, write-once}
    L3 --> L4{4. Independent review<br/>blind check, gates, static review, flake runs}
    L4 -- findings, under the limit --> M
    L4 -- findings, limit reached --> BL
    L4 -- passed --> L5[5. Audit trail<br/>every event and file hashed]
    L5 --> L6([6. Human sign-off<br/>only on an intact run])
```

**1. Output validation.** Every model call goes through `Context.ask`. The reply is parsed
against what that agent may say (one browser action, a verdict, a Gherkin file, a Python file).
An invalid reply is sent back with the reason it was rejected; after `MAX_OUTPUT_ATTEMPTS`
the stage raises `StageBlocked`. Provider timeouts and errors count as failed attempts. Nothing
unvalidated reaches the next stage.

**2. Containment.** The executor can only navigate to page names from the spec, and the browser
aborts any request to a host outside the system under test, including link clicks and
redirects. Page content is passed to the model marked as untrusted data. Secrets reach the
browser only through the harness.

**3. Least privilege.** Every write goes through the artifact store, which checks the actor's
allowed paths and refuses to overwrite anything. A refused write is itself an audit event.

**4. Independent review.** Each piece of model work is checked by a different actor: the
Gherkin by the design gate, each manual result by the blind checker, the generated code by the
static review and then by repeated execution. Findings go back to the producer as feedback,
up to the round limit.

**5. Audit trail.** Every event is a line in `audit.jsonl` that includes the hash of the line
before it, and every file written gets its SHA-256 recorded:

```json
{"seq": 76, "actor": "execution-checker", "event": "check.finished",
 "data": {"tc": "TC-005", "verdict": "CONFIRMED_FAIL"},
 "prev": "9c1e…", "hash": "41ab…"}
```

`python -m qa_audit verify` recomputes the chain and every file hash, and lists anything
edited, removed or added.

**6. Human sign-off.** `review` first runs the same integrity check, refuses blocked runs,
agents as reviewers and a second decision, and records the hash of the exact `PR.md` that was
approved.

**Failing closed.** When a layer gives up, the stage is marked `run.blocked` with the reason,
the graph goes straight to the end, and the run finishes `BLOCKED`. Later stages do not run on
unchecked work, and a blocked run cannot be approved.

**Changing a guardrail.** Rules live in code, are versioned with the repo, and each one has a
test that breaks only that rule. Loosening a rule means changing its test too, which shows up
in code review. The limits a run used are in its first audit event.

The full catalog, with where each control is enforced and the test that proves it, is in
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
