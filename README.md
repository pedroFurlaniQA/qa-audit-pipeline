# qa-audit-pipeline

A QA process run by agents and built to be audited. From a set of requirements it designs
Gherkin scenarios, executes them by hand in a real browser, has a second agent re-judge every
result blind, and publishes a test report. A scenario that fails becomes a bug candidate:
it is reproduced on video and packaged with a report and the scenario, so a QA engineer can
decide whether it is really a bug before any ticket exists. Then the pipeline decides what may
be automated, writes and verifies the automated tests, and stops at a pull request package
that only a human can approve. Before it stops, it deletes the test data it created in the
database, proves the database is clean, and reports what every model call cost and which agent
could run on a cheaper model.

Requirements are tested at the level where each one belongs: through the user interface, at
the API, or at the integration level, where the data the backend stored is checked as well.
What the agents are told about testing comes from a knowledge base of rule cards based on the
ISTQB syllabi, ISO/IEC/IEEE 29119 and ISO/IEC 25010, retrieved for each task, and the rules
that matter are enforced by the gates, clean code in the generated tests included.

Each agent has one job, can write in one place, and has its work checked by someone else.
Everything that happens is recorded in a hash-chained audit trail, so a run can be verified
afterwards: nothing edited, nothing removed, nothing added.

```mermaid
flowchart TD
    S([requirements + acceptance criteria]) --> F[0. field-scout<br/>system inputs vs field catalog]
    F --> D[1. test-designer<br/>writes Gherkin]
    D --> DG{design-gate<br/>lint + coverage}
    DG -- findings --> D
    DG -- approved --> E1[2. manual-executor<br/>TC-001]
    DG -- approved --> E2[2. manual-executor<br/>TC-002]
    DG -- approved --> E3[2. api-executor /<br/>integration-executor<br/>scenarios below the UI]
    KB[(knowledge base<br/>ISTQB, ISO, clean code)] -. "rule cards<br/>for the task" .-> D
    KB -.-> BG
    KB -.-> A
    E1 --> C[3. execution-checker<br/>blind re-judgement from evidence]
    E2 --> C
    E3 --> C
    C --> R[4. test-reporter<br/>report, bug candidates, coverage]
    R --> BG[5. bug-reproducer + bug-analyst<br/>video, report and scenario<br/>for each failed scenario]
    BG --> G{6. automation-gate<br/>policy per scenario}
    G -- eligible --> A[7. automation-engineer<br/>pytest + Playwright]
    A --> V{8. automation-verifier<br/>static and clean code review,<br/>3 runs, mutation check}
    V -- findings --> A
    V -- verified --> J[9. test-data-janitor<br/>deletes the run's rows]
    G -- nothing eligible --> J
    DG -. limit reached .-> J
    V -. limit reached .-> J
    J --> CA{cleanup-auditor<br/>database back to baseline?}
    CA --> CO[10. cost-auditor<br/>tokens, cost, routing advice]
    CO -- all controls passed --> P[11. pr-builder<br/>pull request package]
    P --> T{{12. QA triage<br/>is each bug candidate a real bug?}}
    BG -. triage package .-> T
    T -- confirmed --> TK[ticket-writer<br/>ticket ready to file]
    T -- rejected, with a reason --> H
    TK --> H([13. human reviewer<br/>approve or request changes])
    CO -. "anything blocked, data left behind or budget spent" .-> B([BLOCKED])
```

Cleanup and the cost audit sit on every path, including the blocked ones: a run that fails
still removes its test data and still shows what it spent.

## The agents

| # | Actor | Decides by | Responsibility | Checked by |
|---|-------|-----------|----------------|------------|
| 0 | `field-scout` | rules | Compares the inputs of the system with the QA's field catalog and proposes entries for what is missing | human |
|   | `standards-librarian` | rules | Retrieves from the knowledge base the rule cards that fit each agent's task, and records which ones were given | human, who signs the cards |
| 1 | `test-designer` | LLM | Writes Gherkin scenarios from the requirements, at the test levels each one declares, with boundary values | `design-gate` |
|   | `design-gate` | rules | Lints the Gherkin; requires every acceptance criterion, every declared test level and every demanded technique to be covered | |
| 2 | `manual-executor` | LLM | Executes one UI scenario step by step in a real browser, saving a screenshot and a page snapshot per step. One instance per scenario, in parallel | `execution-checker` |
|   | `api-executor` | rules | Executes one `@api` scenario over HTTP, saving every request and response | `execution-checker` |
|   | `integration-executor` | rules | Executes one `@integration` scenario: the API calls plus read-only checks of what the service stored | `execution-checker` |
| 3 | `execution-checker` | LLM | Re-judges every expected result from the evidence alone, without seeing the executor's verdict | |
| 4 | `test-reporter` | rules | Computes the test report, the list of bug candidates and requirement coverage | human |
| 5 | `bug-reproducer` | rules | Replays each failed scenario in a clean browser session, recording a video, and assembles the triage package | `execution-checker` judges the reproduction |
|   | `bug-analyst` | LLM | Writes an assessment of each candidate: what kind of problem it looks like, and what to check | `qa-triage` |
| 6 | `automation-gate` | rules | Decides per scenario whether automation may start, with a reason code | human |
| 7 | `automation-engineer` | LLM | Writes the automated tests from the actions that were really performed | `automation-verifier` |
| 8 | `automation-verifier` | rules | Reviews the generated code statically, clean code rules included, runs it three times in a row, then takes the expected results away and requires every test to fail | |
| 9 | `test-data-janitor` | rules | Deletes from the database the rows this run created | `cleanup-auditor` |
|   | `cleanup-auditor` | rules | Checks through a read-only connection that nothing from the run is left and every table is back to its size | |
| 10 | `cost-auditor` | rules | Reports tokens and cost per agent, what the routing saved, what was spent on rework, and which tier to trial | human |
| 11 | `pr-builder` | rules | Assembles the pull request description: results, traceability, bug candidates, cleanup, cost, checklist | human |
| 12 | `qa-triage` | a person | Watches the video, reads the report and decides whether each bug candidate is a real bug | |
|    | `ticket-writer` | rules | Writes the ticket for a candidate the QA confirmed | |
| 13 | `human-reviewer` | a person | Reviews the pull request and records the decision | |

Five agents use a model, each with the skills in `skills/` and on the model the QA assigned to it in `config/model-routing.yaml`. The rest are deterministic on purpose: a report, a gate or a
verification that an auditor relies on should give the same answer for the same input, and
should not be able to state something the evidence does not support.

### How agents, skills and the workflow fit together

There are 19 agents: 5 that use a model and 14 that are plain code. Two roles are people.

```mermaid
flowchart LR
    subgraph FLOW["Workflow: graph.py, code"]
        direction TB
        N1[stage] --> N2[gate] --> N3[stage]
    end
    subgraph AGENT["One LLM agent = one stage"]
        direction TB
        SK[/"skills (Markdown, QA-owned)"/] --> PR[instructions]
        LS[/"approved lessons"/] --> PR
        PR --> MD[["model, chosen by<br/>model-routing.yaml"]]
        MD --> VA{output<br/>validation}
    end
    FLOW -- "calls the agent of the stage,<br/>with only the data it needs" --> AGENT
    VA -- "validated result<br/>back into the shared state" --> FLOW
```

- **The workflow is code, not a decision of the agents.** `graph.py` fixes the order of the
  stages, the revision loops and the exits. No agent chooses what happens next.
- **One LLM agent is one stage.** It receives a task, answers, and its answer is validated.
- **Agents do not call each other and have no tools.** The executor says "click ref 3" and the
  harness clicks. What one agent produced reaches the next one through the graph, filtered:
  the checker gets the evidence, not the executor's verdict.
- **What an agent knows is its skills.** A skill is a Markdown file in `skills/`, with a
  version. `skills/manifest.yaml` says which skills each agent loads; an agent's instructions
  are those skills concatenated, plus the approved lessons that apply to it. No prompt lives in
  Python code.
- **A skill shared by several agents is written once.** The step vocabulary is read by the
  designer, the executor and the engineer, and also by the design gate, so the four cannot
  disagree about what a step means.

| Agent | Skills it loads |
|-------|-----------------|
| `test-designer` | `gherkin-writing`, `step-vocabulary`, `test-design-techniques`, `service-test-design`, `test-data-placeholders`, `standards`, `learned-patterns` |
| `manual-executor` | `manual-execution`, `step-vocabulary`, `test-data-placeholders`, `untrusted-content` |
| `execution-checker` | `evidence-judgement`, `service-evidence`, `untrusted-content` |
| `bug-analyst` | `bug-analysis`, `service-evidence`, `standards`, `untrusted-content` |
| `automation-engineer` | `playwright-automation`, `service-automation`, `clean-test-code`, `step-vocabulary`, `test-data-placeholders`, `standards` |

Fifteen skills in total. Skills say how the job is done in this pipeline; the rule cards of the
knowledge base, retrieved per task, say what the testing standards require for the case at hand. The version and SHA-256 of every skill, and the list each agent loaded,
are written into the first event of every run.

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
        R8[Field catalog for<br/>generated test data]
        R9[Model routing,<br/>prices and budget]
        R10[Database cleanup rules]
        R11[Loop limits]
        R12[Skills, evaluation sets<br/>and lessons]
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
| 3 | Step vocabulary: the sentences a scenario may use | `skills/step-vocabulary/vocabulary.yaml` | designer, executor, engineer, design gate | design gate G014 |
| 4 | Design gate rules | `gherkin.py` (`lint`, `MAX_STEPS`) | design gate | `tests/test_gherkin.py` |
| 5 | Automation entry policy | `stages/gate.py` (`REASONS`, `decide`) | automation gate | `tests/test_verifier.py` |
| 6 | Static review rules and the test harness | `stages/verify.py`, `stages/automation.py` | verifier, pytest | `tests/test_verifier.py` |
| 7 | Roles, write permissions, who reviews whom | `agents.py` | artifact store, audit log | `tests/test_audit.py` |
| 8 | Loop limits, flake runs, parallelism | `.env` | every stage | recorded in the first audit event |
| 9 | Field catalog: every input of the system and how its test value is generated | `specs/<feature>.fields.yaml` | fake field generator, field scout, design gate | `fakedata.load_catalog`, design gate G010/G012 |
| 10 | Which model each agent uses, prices and the run budget | `config/model-routing.yaml` | every model call, cost auditor | `routing.load_routing`, refuses an incomplete file |
| 11 | Which tables hold test data and how to recognise it | `database.cleanup` in the spec | janitor, cleanup auditor | cleanup auditor, read-only, against the pre-run baseline |
| 12 | Skills: what each LLM agent is told | `skills/*/SKILL.md`, `skills/manifest.yaml` | the five LLM agents | `skills.load_skills`, refuses a broken set |
| 13 | Evaluation sets: cases with a known answer, and a threshold per agent | `evals/<agent>.yaml` | `python -m qa_audit eval` | the evaluation itself |
| 14 | Test design techniques and boundaries required per requirement | `techniques`, `boundaries` in the spec | designer, design gate | design gate G016/G017 |
| 15 | Which models can read screenshots | `vision` in `config/model-routing.yaml` | execution checker | recorded per call in the audit trail |
| 16 | Lessons the agents carry between runs | `skills/lessons.yaml` | the agent each lesson names | only approved lessons load |
| 17 | A known-good scenario set for a dry run (optional) | `specs/<feature>.offline.feature` | offline mode | the dry run itself |
| 18 | The test levels each requirement is verified at | `levels` in the spec | designer, design gate | design gate G018/G019 |
| 19 | The API contract: endpoints, methods and request fields | `system_under_test.api` in the spec | designer, design gate, API and integration executors | `spec.load_spec`, design gate G020 |
| 20 | The knowledge base: rule cards, their sources and who reviewed them | `knowledge/sources.yaml`, `knowledge/rules/*.yaml`, `knowledge/local/` | standards librarian, designer, analyst, engineer | `knowledge.load_knowledge`, `python -m qa_audit knowledge check` and `eval` |
| 21 | Clean code rules for generated tests | `stages/verify.py` (`_clean_code`), `skills/clean-test-code` | engineer, verifier | static review C001 to C006 |
| 22 | The product's documentation and business rules, for the designer and the analyst | `knowledge/product/*.md` | standards librarian | `python -m qa_audit knowledge search` |
| 23 | How the knowledge base is searched: embedder, weights, how many items of each kind | `knowledge/config.yaml` | standards librarian | `knowledge.load_knowledge`, `knowledge eval` |
| 24 | What the pipeline learned: approved examples, known pitfalls, feedback counts | `knowledge/examples.yaml`, `pitfalls.yaml`, `feedback.yaml` | designer | only entries approved through `python -m qa_audit learn`; regression check on every approval |
| 25 | Guardrails added to the design gate after a mistake it missed | `knowledge/guardrails.yaml` | design gate | tested against the mistake and against known-good scenarios before it is accepted |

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
    risk: high                 # becomes the suggested severity of any bug found against it
    acceptance_criteria:
      - id: AC-003-2
        text: An order subtotal of exactly 100.00 ships free, shown as "Shipping free".
```

The QA's obligations here:

- **Write criteria that can be observed.** "Shows `Shipping free`" can be checked on a page;
  "shipping works correctly" cannot. The checker can only confirm what the criterion lets it see.
- **Name the boundaries.** The seeded defect in this repo is only found because AC-003-2 says
  *exactly 100.00*. Agents test what the criteria imply; they do not invent business rules.
  The same criterion is what the QA compares a bug candidate against during triage.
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
into code). They are defined once, in `skills/step-vocabulary/vocabulary.yaml`; the text the
agents read, the design gate and the offline stand-in are all generated from that file.

| Kind | Sentence | Becomes in the automated test |
|------|----------|-------------------------------|
| Given / When | `the user is on the "<page name>" page` | `page.goto(f"{base_url}/...")` |
| Given / When | `the user types "<text>" into the "<field label>" field` | `page.get_by_label(...).fill(...)` |
| Given / When | `the user clicks the "<visible name>" button` (or link) | `page.get_by_role(...).click()` |
| Then | `the user should see "<text>"` | `expect(page.get_by_text(...)).to_be_visible()` |
| Then | `the user should not see "<text>"` | `expect(...).not_to_be_visible()` |
| Then | `the URL should contain "<text>"` | `expect(page).to_have_url(re.compile(...))` |

These are the sentences of the UI level. The API and integration levels have five more, with
"the client" as the actor; they are listed under
[Test levels](#c-test-levels-api-integration-and-the-backends-data).

Steps are always written in the third person, about the user: "the user clicks", never
"I click". A scenario describes behaviour of the product from the user's side, not the
tester's own actions, and it has to read the same whoever executes it. Rule G013 rejects a
step that contains "I", "my", "me", "we" or "our" outside a quoted value.

A small vocabulary is deliberate: every step stays executable by hand and by code, and every
Then step carries a quoted value that the checker and the assertion can compare exactly. A
step that is not one of these sentences is rejected by the design gate (G014), and so is a
step that names a field, button or link that does not exist on any page (G015).

To add a sentence:

1. Add an entry to `skills/step-vocabulary/vocabulary.yaml` with an `id`, a `role` (`action`
   for Given/When, `assertion` for Then), the `sentence` with its quoted values as `"<name>"`,
   and the `automation` code it corresponds to. The agents and the gate pick it up from there.
2. Bump `version` in `skills/step-vocabulary/SKILL.md`.
3. If it is a new kind of action or assertion (not a variant of an existing one), teach the
   harness to perform it: the executor's action schema in `stages/manual.py` and the offline
   stand-in in `offline.py`.
4. Add a case that uses it to `evals/manual-executor.yaml` and run `python -m qa_audit eval`.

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
| G012 | A step types a hand-written value into a field the catalog says is generated |
| G013 | A step is written in the first person ("I click") instead of the third ("the user clicks") |
| G014 | A step is not a sentence of the step vocabulary, or is an action in a Then / an assertion in a Given or When |
| G015 | A step names a page, field, button or link that does not exist in the UI inventory |
| G016 | A requirement declares a boundary and no `@boundary` scenario types the value below, at or above it |
| G017 | A requirement demands a technique (`boundary`, `negative`, `equivalence`) and no scenario is tagged with it |
| G018 | A scenario has two test level tags, or uses a step of another level (a browser step in an `@api` scenario) |
| G019 | A requirement declares a test level (`levels`) and none of its scenarios is at that level |
| G020 | A step calls an endpoint, sets a request field or names a table or column that does not exist |
| G021 | A high-risk requirement has no scenario tagged with a technique: only its happy path is tested |

To add a rule: add a check to `gherkin.lint` with a new id, and add a case to the
parametrised test in `tests/test_gherkin.py` that breaks only that rule. A rule without a test
that proves it fires is not a control.

### 5. Automation entry policy

Not everything that was tested should be automated. The QA writes the policy; the gate applies
it the same way every time and records a reason code for every scenario.

| Reason | Automated | Meaning | What unblocks it |
|--------|-----------|---------|------------------|
| `ELIGIBLE` | yes | Passed manually, confirmed by the independent check | |
| `SUSPECTED_BUG` | no | Fails against the current build; a bug candidate awaiting triage | The bug is fixed, or the scenario is corrected, and the run is repeated |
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
| A005 | A test has no `expect(...)` and no `assert` |
| A006 | An approved scenario has no test, or a test covers something not approved |
| A007 | It hardcodes a URL instead of using `base_url` |
| A008 | It contains a secret value |
| A009 | The suite could not be run to completion |
| A010 | A test fails or is flaky over `FLAKE_RUNS` consecutive runs |
| A011 | A test still passes when the expected result of its scenario is taken away: the text removed from the page, or the response and the stored rows withheld (mutation check) |
| C001 | A test has more than 30 statements |
| C002 | A test has a branch, a loop or exception handling |
| C003 | The file has a `print`, a `breakpoint` or a debugger call |
| C004 | Something is imported and never used, or a test asks for a fixture it does not use |
| C005 | Two tests have the same body |
| C006 | An element is located by page structure (`page.locator` with CSS or XPath) instead of role, label or text |

The harness the tests run in is written by the pipeline, not by the engineer agent:
`conftest.py` provides the `page`, `api`, `db`, `base_url`, `data` and `fake` fixtures and
`pytest.ini` turns on strict markers. `api` is the only way a test reaches the service and `db`
is a read-only connection that can count rows and nothing else. Both live in `stages/automation.py`. If the team's suite needs a new fixture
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

### 8. Loop limits

| Setting | Default | Why the QA sets it |
|---------|---------|--------------------|
| `MAX_DESIGN_ROUNDS` | 2 | Revisions the designer gets before the run is `BLOCKED` |
| `MAX_AUTOMATION_ROUNDS` | 2 | Revisions the engineer gets before the run is `BLOCKED` |
| `MAX_OUTPUT_ATTEMPTS` | 2 | Retries per model call when the reply is invalid |
| `FLAKE_RUNS` | 3 | Consecutive passes required from the generated suite |
| `MAX_PARALLEL` | 3 | Scenarios executed at the same time |
| `CALL_TIMEOUT` | 60 | Seconds before a model call counts as failed |

All of them are written into the `run.started` event, together with the hashes of the spec, the
test data, the field catalog and the routing file, so an auditor can see under which rules a
run was approved.

### 9. Field catalog and the fake field generator

An agent that needs a name, an email or a phone number has two bad options: copy one from the
database (real customer data ends up in prompts, screenshots and test code) or make one up
(unpredictable, sometimes a real person's address, impossible to find again). The pipeline
gives it neither. Values for the system's fields come from a small Python script,
[`src/qa_audit/fakedata.py`](src/qa_audit/fakedata.py), driven by a catalog the QA writes.

```yaml
# specs/tessera-store.fields.yaml
fields:
  customer_email:
    page: register          # where the input is
    label: Email            # its label in the UI
    generator: email        # -> <run tag>.<random>@example.test
  customer_phone:
    page: register
    label: Phone
    generator: phone
    pattern: '\+55 \d{2} 9\d{4}-\d{4}'   # the generated value must match, or the catalog is rejected

not_generated:              # inputs the QA decided NOT to generate, with the reason
  - page: login
    label: Password
    reason: secret, from the test data file
```

| Generator | Produces | Options |
|-----------|----------|---------|
| `first_name`, `last_name`, `full_name` | A name from a fixed list of fictional names | `max_length` |
| `email` | `<run tag>.<random>@example.test` (a domain reserved for testing) | `max_length`, `pattern` |
| `phone` | `+55 DD 9XXXX-XXXX` | `pattern` |
| `text` | `<run tag>` plus two words | `max_length` |
| `number` | An integer | `min`, `max` |
| `choice` | One of the listed values | `choices` |

How the values are used:

- In Gherkin a generated field is `{{fake.customer_email}}`; in the automated tests it is
  `fake["customer_email"]`. The agents only ever write the placeholder.
- The harness generates the value at the moment of typing. Inside one scenario the same
  placeholder gives the same value, so a scenario can type a name and then expect to see it.
  Each scenario, and each run of each automated test, gets its own values.
- Values are a function of the run tag and the scenario, so a failure can be reproduced.
- The run tag is part of every generated email and text, which is how the cleanup finds the
  rows this run created (section 11).

See what the catalog produces, without running anything else:

```
python -m qa_audit.fakedata specs/tessera-store.fields.yaml --tag qademo
```

**Who keeps the catalog up to date: the QA owns it, the agent proposes.** The alternative,
letting an agent edit the catalog when it meets a new field, was rejected on purpose: the
catalog decides what data enters the system under test, which makes it a rule file, and agents
do not write their own rules. Instead:

```mermaid
flowchart LR
    A[QA writes the catalog] --> B[field-scout opens every page<br/>and lists its inputs]
    B --> C{every input in the catalog<br/>or under not_generated?}
    C -- yes --> D[run continues]
    C -- no --> E[00-intake/field-proposals.yaml<br/>a proposed entry per missing input]
    E --> F[listed under Setup gaps<br/>in the pull request]
    F --> G[QA reviews, adjusts and copies<br/>the entry into the catalog]
    G --> A
```

1. At the start of every run the `field-scout` opens each page in the spec and compares its
   inputs with the catalog.
2. An input that is neither in `fields` nor in `not_generated` is a gap. The scout writes a
   proposed entry for it (generator guessed from the input type and label) and the gap goes
   into the pull request under "Setup gaps for the QA engineer".
3. The QA reviews the proposal, corrects it if needed and copies it into the catalog, or lists
   the input under `not_generated` with a reason.
4. Until then the agents cannot use the field: the design gate rejects a placeholder that is
   not in the catalog (G010) and a hand-written value typed into a catalogued field (G012).
   A catalog entry whose input no longer exists is reported as stale.

To add a kind of value (a tax id, a postal code), add one function to `GENERATORS` in
`fakedata.py`. `load_catalog` generates each field twenty times when the file is loaded, so a
rule that cannot be satisfied is caught before the run starts.

### 10. Model routing, prices and budget

Not every task needs the strongest model. The QA decides which model each agent uses, writes
down why, and sets a budget. The file is copied into `00-intake/` and its hash is recorded.

```yaml
# config/model-routing.yaml
tiers:
  economy:  {model: anthropic/claude-haiku-5-5,  usd_per_mtok_input: 1.00,  usd_per_mtok_output: 5.00}
  standard: {model: anthropic/claude-sonnet-5-5, usd_per_mtok_input: 3.00,  usd_per_mtok_output: 15.00}
  premium:  {model: anthropic/claude-opus-5-5,   usd_per_mtok_input: 15.00, usd_per_mtok_output: 75.00}

routing:
  manual-executor:
    tier: economy
    why: The most calls by far. Each one is a single constrained JSON action, validated, and re-checked by another agent.

baseline_tier: premium      # the cost report compares against every agent on this tier
budget:
  max_run_usd: 5.00         # the run is blocked when this is reached
```

The prices in the bundled file are illustrative. Replace them with the prices of your provider
or contract before reading the cost report as money. Any LiteLLM model string works, so tiers
can mix providers or point at a local model.

How to choose a tier for a task:

| The task | Tier | Bundled example |
|----------|------|-----------------|
| Few calls, open-ended, and everything downstream depends on it | strongest | `test-designer` |
| Many calls, each small, tightly constrained and checked by someone else | cheapest | `manual-executor` |
| A judgement that acts as a control | middle or above, and a different model from the one it checks | `execution-checker` |
| Structured generation that is verified mechanically afterwards | middle | `automation-engineer` |

Every model call is metered when it happens (agent, model, tokens, cost, accepted or rejected)
and written to the audit trail. After the run the `cost-auditor` writes
`10-cost/cost-report.md` and `10-cost/usage.json`:

| What it reports | Why it matters |
|-----------------|----------------|
| Calls, tokens and cost per agent, and each agent's share | Shows where the money goes; usually one agent dominates |
| The same calls priced on the baseline tier | What the routing saved, in money and in percent |
| Rework: rejected replies and revision rounds | Tokens paid for twice; a cheap model that needs retries is not cheap |
| One recommendation per agent | A concrete next trial, with the signal it rests on |

| Recommendation | When | What the QA does |
|----------------|------|------------------|
| `DOWNGRADE CANDIDATE` | No rejected output and no rework, and a cheaper tier exists | Trial the cheaper tier; keep it only if the gates and the checker's agreement do not get worse |
| `REVIEW` | 20% or more of the replies were rejected, a gate sent the work back, or results were disputed | Tighten the prompt first; move up a tier if it repeats |
| `KEEP` | Clean, and already on the cheapest tier | Nothing |

From the bundled offline run (token counts are estimates in offline mode):

| Agent | Tier | Calls | Input tokens | Cost | Share | Recommendation |
|-------|------|-------|--------------|------|-------|----------------|
| test-designer | premium | 1 | 6,375 | $0.1735 | 50% | DOWNGRADE CANDIDATE |
| manual-executor | economy | 33 | 56,074 | $0.0584 | 17% | KEEP |
| execution-checker | standard | 17 | 18,011 | $0.0585 | 17% | DOWNGRADE CANDIDATE |
| bug-analyst | standard | 1 | 2,423 | $0.0100 | 3% | DOWNGRADE CANDIDATE |
| automation-engineer | standard | 1 | 6,998 | $0.0483 | 14% | DOWNGRADE CANDIDATE |

53 calls, $0.3487, 79% less than the same calls with every agent on the premium tier.

The table also shows where tokens go: the executor makes one call per step and sends its
skills every time, so it reads 56,000 tokens to write 468. That is the reason it is on the
cheapest tier, and the first place to apply prompt caching with a real provider. The three
API and integration scenarios add no executor calls at all: they are executed by code, and
only the checker's seven judgements on them use a model. The designer and the engineer cost
more than before because they now read the rule cards and the skills for the levels below
the UI.

Figures are for the bundled spec: ten scenarios, seven through the UI.

A recommendation is a prompt for a trial, not a change. Only a person edits the routing file,
and one clean run is not enough evidence to move a tier: change one agent at a time and compare
the gate results and the cost report of the next runs.

### 11. Test data cleanup rules

Tests that create records leave them behind unless someone removes them, and a database full
of generated customers is slower, misleading in reports, and a mess for the next tester. The
QA declares where test data can land; the pipeline removes it and then proves it is gone.

```yaml
system_under_test:
  database:
    path: ../.data/store.db
    cleanup:
      - table: customers        # a table a test can write to
        marker_column: email    # the column that receives a generated, tagged value
      - table: email_outbox
        marker_column: recipient
```

1. Before the first stage, the pipeline records how many rows every table has
   (`00-intake/db-baseline.json`).
2. During the run, every generated email and text carries the run tag, for example
   `qadaca752c.4f1a9e@example.test`.
3. After the last test, on every path including a blocked run, the `test-data-janitor` deletes
   from each declared table the rows whose marker column contains the run tag.
4. The `cleanup-auditor`, a different actor with a read-only connection, searches every column
   of every table for the run tag, declared or not, and compares every table's row count with
   the baseline. Anything left makes the run `BLOCKED`, and a blocked run cannot be approved.

| Stays (in the run directory and the project) | Goes (from the database) |
|----------------------------------------------|--------------------------|
| Scenarios, screenshots and page snapshots | Every row created by the manual execution |
| Test report, bug packages with their videos, traceability | Every row created by the automated test runs and by bug reproductions |
| The automated tests and their results | Rows created as a side effect, such as queued emails |
| The audit trail, with what was created and deleted per table | |

The QA's obligations here:

- **Declare every table a test can write to, including side effects.** The bundled system
  queues a welcome email when a customer is created. Leave `email_outbox` out of the rules and
  the run ends `BLOCKED` with "email_outbox: 4 row(s) created by this run are still in the
  database".
- **Make sure each declared table receives a tagged value.** The `email` and `text` generators
  carry the tag; a table that only receives names or numbers cannot be cleaned by tag.
- **Give the cleanup a database user that can only delete from the declared tables.** The
  janitor deletes by run tag only, so data that was there before, and data from other runs, is
  never touched; a narrow grant makes that a property of the environment too.

### 12. Dry run before spending tokens

Before pointing a model at a new spec, the QA can write a known-good feature file next to it
(`<feature>.offline.feature`) and run the pipeline offline. That checks the spec, the test
data, the field catalog, the cleanup rules, the pages and the harness end to end without a
model, and running it with `--inject` proves the controls fire on this setup too.

### Setup checklist

- [ ] Every requirement has an id, a title, a risk and at least one acceptance criterion
- [ ] Every acceptance criterion states an observable result, with the exact text where there is one
- [ ] Boundaries and error cases are written as criteria, not left for the agents to guess
- [ ] Every page an agent needs is listed under `pages`, and nothing else
- [ ] Test data uses dedicated test accounts; every sensitive value is listed under `secrets`
- [ ] Scenarios that need human judgement are planned as `@manual`
- [ ] Someone is named to triage bug candidates after each run; the pull request cannot be approved until they do
- [ ] Every requirement with a numeric limit declares `boundaries`; every high-risk requirement lists its `techniques`
- [ ] The skills have been read by the team and adapted to the product's vocabulary and conventions
- [ ] `python -m qa_audit eval` passes for every agent on the models in the routing file
- [ ] `vision` is set correctly for every tier in the routing file
- [ ] Gate rules, automation policy and static review rules have been read and agreed by the team
- [ ] Any new fixture or import the tests need has been added to the harness by a person
- [ ] Loop limits are set in `.env`
- [ ] Every input of the system is in the field catalog or under `not_generated` with a reason (the field scout reports zero gaps)
- [ ] No scenario or test contains a hand-written name, email, phone or document
- [ ] Every LLM agent has a tier and a written reason in the routing file; the checker's model differs from the executor's
- [ ] Prices in the routing file are the real ones, and the run budget is set
- [ ] Every table a test can write to, side effects included, is declared under `database.cleanup`
- [ ] Every requirement lists the test levels it is verified at; a rule the service enforces is tested at the API
- [ ] The API contract in the spec lists every endpoint a scenario may call and maps its request fields to the field catalog
- [ ] Every rule card has been compared with the section it cites and signed (`reviewed_by`); `knowledge check` reports zero unreviewed
- [ ] The team's own testing rules are cards too, with a source, and `knowledge eval` passes
- [ ] The product's business rules are written in `knowledge/product/`, and `knowledge search` finds the right passage for each requirement
- [ ] Someone is named to run `learn collect` after each run and to decide the proposals
- [ ] The learned files and the ledger are reviewed in pull requests, like the rest of the setup
- [ ] The clean code rules and their limits have been read and agreed by the people who will maintain the tests
- [ ] An offline dry run passes, and the `--inject` runs show each control firing

### Who does what

| Activity | QA engineer | Agents | Human reviewer |
|----------|:-----------:|:------:|:--------------:|
| Write requirements, criteria, risk and test data | owns | | consulted |
| Define gate rules, automation policy, review rules, harness | owns | | consulted |
| Maintain the field catalog | owns | propose entries | |
| Choose the model per agent, prices and budget | owns | recommend trials | consulted |
| Declare the cleanup rules | owns | | |
| Delete the run's test data and verify the database | monitors | do (rules) | |
| Write scenarios, execute, check, write tests | monitors | do | |
| Compute report, gate decisions, verification, PR package | monitors | do (rules) | |
| Write and version the skills; decide which agent loads which | owns | follow them | |
| Maintain the evaluation sets and run them before changing a skill or a model | owns | are measured | |
| Approve lessons from triage into `skills/lessons.yaml` | owns | propose | |
| Write the product's documentation and business rules for the agents | owns | read the passages that fit their task | consulted |
| Approve, edit or reject what a run teaches (examples, pitfalls, feedback) | owns | propose (rules) | |
| Write a guardrail from a mistake the gate missed | owns | never | consulted |
| Write, review and sign the rule cards of the knowledge base | owns | receive the cards that fit their task | consulted |
| Declare the API contract and the test levels of each requirement | owns | | |
| Decide whether each bug candidate is a real bug | owns | prepare the package | |
| File the ticket of a confirmed bug in the tracker | owns | write the ticket | |
| Settle disputed results | owns | | consulted |
| Approve or request changes on the pull request | | never | owns |
| Change a rule after a run, and rerun | owns | | informed |

## Making the agents precise: seven mechanisms, and what the QA does for each

Guardrails stop an agent from doing damage. These seven make it do the job well, and each one
needs something from the QA engineer. For every mechanism below: what it is, where it lives,
the steps to adopt it on your own system, and how to see it working.

```mermaid
flowchart TD
    S1[1. Skills<br/>what the agent is told] --> AG((LLM agent))
    S2[2. UI inventory<br/>what really exists on the pages] --> AG
    S4[4. Test design techniques<br/>what good coverage means] --> AG
    S6[6. Lessons from triage<br/>what went wrong before] --> AG
    AG --> OUT[output]
    OUT --> S5[5. Checker with vision<br/>judges text and screenshot]
    OUT --> S7[7. Mutation check<br/>does the test really detect the failure?]
    S3[3. Evaluation sets<br/>measured accuracy per agent] -. "before changing a skill,<br/>a lesson or a model" .-> AG
```

### 1. Skills, versioned and owned by the QA

**What it is.** Everything an LLM agent is told lives in `skills/<name>/SKILL.md`: instructions,
good and bad examples, the exact output format. `skills/manifest.yaml` assigns skills to agents.

**Steps for the QA.**

1. Read the nine bundled skills. They are written for a generic web application.
2. Adapt them to your product: your naming for pages and elements, your locator conventions
   (`data-testid` instead of roles, for example, in `playwright-automation`), your team's
   Gherkin style in `gherkin-writing`. Keep the output formats: the validators depend on them.
3. To add knowledge that several agents need, create a new folder with a `SKILL.md` (front
   matter with `name`, `description`, integer `version`, then the body) and add it to each
   agent's list in `manifest.yaml`. A skill no agent uses is rejected, and so is a missing one.
4. Bump `version` whenever you change a skill, and run the evaluation sets (mechanism 3) before
   and after. A skill change is a change to how every future run behaves.
5. Review skill changes in pull requests like code. The hash of each skill is in every run's
   audit trail, so two runs can always be compared by what the agents were told.

**See it working.** `python -m qa_audit run ... --offline`, then open the first line of
`audit.jsonl`: `skills` lists each skill with its version and hash, `agent_skills` lists what
each agent loaded.

### 2. UI inventory for the designer

**What it is.** Before anything is designed, the `field-scout` opens every page in the spec and
records its fields, buttons and links exactly as the interface names them
(`00-intake/ui-inventory.json`). The designer receives it, and the design gate rejects a step
that names an element that exists nowhere (G015). Without it, a model writes "clicks the Sign
in button" for a button called "Log in", and the failure shows up three stages later.

**Steps for the QA.**

1. List every page a test may visit under `system_under_test.pages` in the spec. The inventory
   only covers listed pages.
2. Give every interactive element an accessible name (a label, an `aria-label`, visible text).
   An element without a name cannot be referred to in a step. Unnamed elements are worth
   reporting as accessibility defects anyway.
3. For pages that only show content after an action (a dialog, a result list), the inventory
   holds what is visible on load. Until the scout can follow flows, write the scenarios for
   those elements by hand or add the state as its own page.
4. After a run, read `00-intake/ui-inventory.json` once: it is also a quick review of how the
   product names things.

**See it working.** The inventory file of any run; and `tests/test_pipeline_e2e.py`, where a
scenario that clicks "Sign in" is rejected with "no button called "Sign in" exists on any page;
the buttons are [...]".

### 3. Evaluation sets per agent

**What it is.** A file per LLM agent in `evals/`, with cases whose right answer is known and a
threshold. `python -m qa_audit eval` runs every case through the same path a run uses (skills,
routed model, output validation, retries, metering) and reports accuracy and cost per agent.

| Agent | A case is | It passes when |
|-------|-----------|----------------|
| `execution-checker` | A Then step and a page evidence | The verdict matches the known one |
| `manual-executor` | A step and a page | The action lands on the right element, or the verdict is right, or it says "cannot" when the element is missing |
| `bug-analyst` | A failed scenario with its evidence | The classification is the known one |
| `test-designer` | A spec | The first draft passes the design gate with no findings |
| `automation-engineer` | Recorded scenarios | The code passes the static review with no findings |

**Steps for the QA.**

1. Run `python -m qa_audit eval` on the models in your routing file and record the result as
   the baseline.
2. Add cases from your own product. The most valuable ones are real mistakes: every time an
   agent gets something wrong in a run (a disputed result, a rejected bug candidate, a wrong
   click), turn it into a case with the right answer.
3. Set each `threshold` to what you are willing to rely on. The bundled value is 0.9.
4. Run the evaluation before and after every change to a skill, a lesson, or the routing.
   A change that lowers a score does not go in.
5. Before following a `DOWNGRADE CANDIDATE` recommendation of the cost auditor, trial the
   cheaper tier: `python -m qa_audit eval --agent execution-checker --tier economy`.
6. Put `python -m qa_audit eval` in CI for pull requests that touch `skills/`, `evals/` or
   `config/model-routing.yaml`. It exits with an error when an agent is below its threshold.

**See it working.** Offline, the scripted stand-in scores 100% on four agents and 2 of 3 on the
bug analyst: it cannot notice that a scenario contradicts its acceptance criterion, and the
evaluation says so. That is what a failing agent looks like:

```
agent                 tier       cases  passed  accuracy  threshold      cost  result
execution-checker     standard      11      11      100%        90%    0.0235  ok
manual-executor       economy        8       8      100%        90%    0.0124  ok
bug-analyst           standard       3       2       67%        90%    0.0153  BELOW THRESHOLD
    failed scenario-contradicts-the-criterion: got PRODUCT_DEFECT (medium confidence)
test-designer         premium        1       1      100%        90%    0.0805  ok
automation-engineer   standard       1       1      100%        90%    0.0123  ok
```

### 4. Test design techniques, demanded in the spec and checked by the gate

**What it is.** One scenario per acceptance criterion is the minimum. The QA states, per
requirement, which techniques are required, and the gate checks they were applied.

```yaml
- id: REQ-003
  title: Shipping cost follows the free-shipping threshold
  risk: high
  techniques: [boundary]
  boundaries:
    - field: Order subtotal     # the label of the input
      value: "100.00"           # the limit itself
      below: "99.99"            # the closest value under it
      above: "100.01"           # the closest value over it
```

| In the spec | The gate requires | Rule |
|-------------|-------------------|------|
| A `boundaries` entry | A scenario tagged `@boundary` typing each of the three values into that field | G016 |
| `techniques: [boundary]` | At least one scenario of the requirement tagged `@boundary` | G017 |
| `techniques: [negative]` | At least one scenario tagged `@negative` (the user does the wrong thing, and is stopped) | G017 |
| `techniques: [equivalence]` | At least one scenario tagged `@equivalence` | G017 |

**Steps for the QA.**

1. For every requirement with a numeric or date limit, declare the boundary with its three
   values. Use the precision of the field: for money with two decimals, 99.99 / 100.00 / 100.01.
2. Make sure there is an acceptance criterion for each side of the limit. The expected result
   of each boundary scenario comes from the criteria, never from the gate.
3. For every requirement where a wrong input must be refused (login, validation, permissions),
   add `negative` to its techniques.
4. Read `skills/test-design-techniques/SKILL.md` and extend it with the techniques your team
   uses (decision tables, state transitions). To have the gate enforce a new one, add it to
   `TECHNIQUES` in `spec.py`.

**See it working.** The bundled spec demands the boundary at 100.00, which is exactly where the
seeded defect is. Remove the `100.01` scenario from the feature and the gate answers "REQ-003
declares a boundary at 100.00 on "Order subtotal": no @boundary scenario types 100.01".

### 5. Checker with vision

**What it is.** The execution checker receives the screenshot of each step together with the
page text, when its model can read images. Text that is in the page but hidden, covered or cut
off counts as not seen. The same applies when it judges a bug reproduction.

**Steps for the QA.**

1. In `config/model-routing.yaml`, set `vision: true` on every tier whose model accepts images
   and `vision: false` on the others. Screenshots are only sent to a tier marked true.
2. Route `execution-checker` to a tier with `vision: true`. Each judgement then costs more
   input tokens; the cost report shows how much.
3. Add cases with visual problems to `evals/execution-checker.yaml` once you have real examples
   from your product (the evaluation format carries text evidence today; see the roadmap).
4. Keep secrets out of screens: password inputs are masked by the browser, but a page that
   prints a secret in plain text will have it in the screenshot.

**See it working.** Every `llm.call` event of the checker has `"images": 1`. A test spies on
the messages and asserts that the checker gets text plus a PNG and the executor gets text only.

### 6. Lessons from triage

**What it is.** When a QA rejects a bug candidate because the scenario was wrong
(`test-error`) or the requirement was unclear (`requirement-unclear`), the mistake was made by
the designer. The pipeline writes a proposed lesson from the QA's comment. Once a person
approves it, it is appended to that agent's instructions in every later run.

```mermaid
flowchart LR
    T[QA rejects BUG-001<br/>as test-error, with a comment] --> P[12-triage/BUG-001-lesson.yaml<br/>proposed lesson]
    P --> A{QA approves?}
    A -- "python -m qa_audit lesson ... --approve" --> L[skills/lessons.yaml]
    L --> D[appended to the designer's<br/>instructions in every run]
    A -- no --> X[nothing changes]
```

**Steps for the QA.**

1. When rejecting a candidate, write the comment as you would brief a new colleague: what was
   wrong and what to do instead. It becomes the lesson.
2. Open the proposed file and rewrite the text if needed, so it reads as an instruction and
   applies beyond that one scenario.
3. Approve it: `python -m qa_audit lesson runs/<run id> BUG-001 --approve --qa "Your Name"`.
4. Run `python -m qa_audit eval --agent test-designer` afterwards. A lesson is a change to the
   instructions, like a skill edit.
5. Keep `skills/lessons.yaml` short. When the same lesson keeps being needed, move it into the
   skill itself and delete it from the list.

**See it working.** After approval, the lesson is under "Lessons from earlier runs" at the end
of the designer's instructions, and only there: other agents do not receive it.

### 7. Mutation check on the generated tests

**What it is.** A test that passes proves little until it has been seen to fail. After the
suite has passed its consecutive runs, the verifier runs it once more with the expected result
of each scenario removed from the page as it appears. Every test must fail. One that still
passes was not checking what its scenario expects, and the round is rejected (A011).

**Steps for the QA.**

1. Nothing to configure: the texts to remove come from the `should see` steps of each scenario.
2. Write expected results with a fixed part. In `"Account created for {{fake.customer_name}}"`
   the check removes "Account created for"; an expectation that is only a generated value has
   nothing fixed to remove and is reported as not mutated.
3. Read the `mutation` block of `08-verification/round-N.json` in the pull request: how many
   tests were mutated, how many failed as they must, and which had nothing to mutate.
4. Scenarios that only assert a URL or an absence are not covered by this check. Give them at
   least one `should see` step if the behaviour allows it.

**See it working.** `python -m qa_audit run specs/tessera-store.yaml --offline --inject vacuous-test`:
the engineer writes tests whose assertion is "the page body is visible". They pass three runs
in a row, and the mutation check rejects all six.

## Standards, clean code, test levels and learning: four more things the QA owns

The agents now work from the profession's own rules, write code a reviewer would accept, and
test below the user interface, and the knowledge base learns from what each run got right
and wrong. Each of the four needs something from the QA engineer. As
before: what it is, where it lives, the steps to adopt it, and how to see it working.

```mermaid
flowchart TD
    subgraph KB["Knowledge base, owned by the QA"]
        direction TB
        SRC[/"sources.yaml<br/>ISTQB, ISO, Clean Code"/] --> CARDS[/"rule cards<br/>when, rule, how, enforced_by"/]
        LOCAL[/"knowledge/local<br/>your licensed documents"/]
    end
    TASK[the task of an agent<br/>a requirement, a failed test,<br/>a level to automate] --> LIB[standards-librarian<br/>lexical retrieval, no model]
    CARDS --> LIB
    LOCAL --> LIB
    LIB -- "the cards that fit" --> AG((designer, analyst,<br/>engineer))
    LIB -. "which cards, for whom" .-> AUD[(audit trail<br/>and pull request)]
    AG --> OUT[scenarios, assessment, tests]
    OUT --> GATE{gates<br/>G and A rules, C rules}
    CARDS -. "enforced_by" .-> GATE
```

### A. The knowledge base: ISTQB, ISO and clean code as rule cards, retrieved per task

**What it is.** A skill tells an agent how to do its job here. It cannot hold every rule of the
profession, and it should not: most rules do not apply to most tasks. The knowledge base holds
those rules as cards, and each agent receives only the cards that match the task in front of it
(retrieval-augmented generation). A card answers the three questions that matter: when the
rule applies, what it requires and how it is done in this pipeline.

```yaml
- id: KB-CTFL-BOUNDARY
  source: ISTQB-CTFL            # an entry of knowledge/sources.yaml
  section: "4.2.2"              # where to open the document
  topic: Boundary value analysis
  agents: [test-designer]       # who receives it when it matches
  keywords: [boundary, limit, threshold, minimum, maximum, edge]
  when: A requirement states a limit, a threshold, a minimum or a maximum.
  rule: Defects concentrate at the edges of a range. Test the limit itself and the closest
        values on each side of it; a typical value does not replace them.
  how: The requirement declares each boundary with its three values. Write one scenario per
       value, entering exactly that value, tagged @boundary.
  enforced_by: [G016, G017]     # the gate rules that fail a run when the card is ignored
  reviewed_by: ""               # the person who compared the card with the section
```

The bundled base has 40 cards from 8 sources:

| Source | Edition | What its cards cover |
|--------|---------|----------------------|
| ISTQB Foundation Level syllabus | v4.0.1 | Testing principles, traceability, test levels and types, the test design techniques, acceptance criteria, entry and exit criteria, prioritisation, the test pyramid, risk, test and defect reports |
| ISTQB Advanced Level Test Automation Engineering syllabus | v2.0 | Layers of a test automation framework, maintainability, API automation |
| ISO/IEC/IEEE 29119-2, -3 and -4 | 2021 | The dynamic test processes, test case specification, test data, incident report, specification-based techniques |
| ISO/IEC 25010 | 2023 | Functional suitability, security of test assets, maintainability of test code |
| Clean Code (Robert C. Martin) | 2008 | Names, small functions, one concept per test, independent and repeatable tests, duplication, dead code |
| Playwright documentation | online | User-facing locators and web-first assertions |

Three choices make it auditable:

- **The cards are this project's words, not the standards' text.** The ISTQB syllabi are free to
  download; the ISO standards are sold. A card cites the section and paraphrases the rule; it
  never quotes. `knowledge/sources.yaml` says how far each reference was checked.
- **Retrieval is hybrid and deterministic.** A word match (BM25 over the topic, the keywords and
  the text) is combined with the similarity of embeddings, in `src/qa_audit/knowledge.py`. With
  the built-in embedder there is no model and no network, so the same task always retrieves
  the same items. An item that matches the task by neither is not returned at all: no rule is
  better than a wrong rule. Section D explains the embedder and how to use a real model.
- **A rule that matters is not left to the agent.** `enforced_by` names the gate rules that
  reject the work when the card is ignored. 27 of the 40 cards are enforced that way; the other
  13 are guidance (decision tables, state transitions, exploratory testing and others), and the
  pull request says which is which.

Who gets cards, and when:

| Agent | Retrieved for | Why |
|-------|---------------|-----|
| `test-designer` | each requirement: its title, criteria, risk, techniques and levels | The technique and the level depend on the requirement |
| `bug-analyst` | each bug candidate | What a defect report must contain and how to classify an anomaly |
| `automation-engineer` | each test level it automates | Clean code, framework layers, API automation or locators |
| `manual-executor`, `execution-checker` | never | They are called once per step; cards on every call would be paid for dozens of times per run and their job is mechanical |

What a run records: the hash of the knowledge base and how many cards nobody has signed (first
event), the base as used (`00-intake/knowledge.json`), one `knowledge.retrieved` event per
retrieval with the cards and their scores, and a "Standards applied" table in the pull request.

**Steps for the QA.**

1. Get the documents. Download the two ISTQB syllabi from istqb.org. Buy ISO/IEC/IEEE 29119
   parts 2, 3 and 4 and ISO/IEC 25010 through your company; do not rely on summaries.
2. Review every bundled card. Open the section it cites, compare, correct `rule` and `how`
   if needed, and sign it: `reviewed_by: "Your Name, 2026-12-01"`. The bundled cards are
   unsigned on purpose, and `python -m qa_audit knowledge check` counts the unsigned ones.
3. Add your company's own rules as cards: the test policy, the definition of done, the
   regulated checks of your domain. Register the document in `knowledge/sources.yaml`
   (title and edition are required), then add cards to a file in `knowledge/rules/`.
4. Write `how` for your product. "Test the boundary" is in the syllabus; "the limit of a
   transfer is in the `limits` table, test it at the API" is what makes the card useful.
5. Decide, card by card, whether it is enforced. If the rule must never be skipped and no gate
   rule checks it, write the gate rule: add it to `src/qa_audit/rules.py`, implement it in
   `gherkin.lint` or `stages/verify.py`, add a test that breaks only that rule, then list it
   under `enforced_by`. A card that names a rule that does not exist stops the run.
6. Choose who receives each card with `agents`. Use `[]` for a card that documents a control
   for people (independence of testing, entry and exit criteria) and is not for an agent.
7. Add keywords in the words your requirements use. Retrieval matches words, not meanings:
   a card about limits is found by "threshold" only if "threshold" is in it.
8. Add a case to `evals/knowledge.yaml` for every new card (a task and the cards it must
   retrieve) and run `python -m qa_audit knowledge eval`. It fails below the threshold.
9. Optional: let the agents read your documents. Put the licensed files in `knowledge/local/`
   as `.md` or `.txt` (or `.pdf`, after `pip install pypdf`). They are cut into passages and
   retrieved next to the cards. The folder is git-ignored. Before you do it, check that your
   licence allows excerpts to be sent to the model provider you use.
10. Set `KNOWLEDGE_TOP_K` in `.env` (default 3 cards per retrieval). More cards cost tokens on
    the designer and the engineer; the cost report shows it.

**See it working.**

```
python -m qa_audit knowledge check
python -m qa_audit knowledge search "the transfer limit is 5000 per day" --agent test-designer
python -m qa_audit knowledge eval
```

Turn the outcome of a run into proposals for the knowledge base, and decide them:

```
python -m qa_audit learn collect runs/<run id>
python -m qa_audit learn list
python -m qa_audit learn approve <proposal id> --qa "Your Name"
python -m qa_audit learn reject <proposal id> --qa "Your Name" --comment "Already covered by rule G016"
python -m qa_audit learn status
```

`check` validates the base and prints the map from gate rules to cards. `search` shows what an
agent would be given for a task. After a run, open the "Standards applied" section of the pull
request and `00-intake/knowledge.json`.

### B. Clean code in the generated tests

**What it is.** The automated tests are merged into a repository and maintained by people, so
they are reviewed like a colleague's code, before any of them is executed. The verifier reads
the code (it parses it; it does not run it) and rejects the file on six rules:

| Rule | Demands | Based on |
|------|---------|----------|
| C001 | A test has at most 30 statements | Clean Code ch. 3 (small functions) |
| C002 | No `if`, loop, `try` or conditional expression in a test | Clean Code ch. 9 (one concept per test) |
| C003 | No `print`, `breakpoint` or debugger call | Clean Code ch. 17 (leftovers) |
| C004 | No unused import; a test asks only for the fixtures it uses | Clean Code ch. 17 (dead code) |
| C005 | No two tests with the same body | Clean Code ch. 17 (duplication) |
| C006 | No element located by CSS or XPath; role, label or text only | ISTQB TAE 4.3.1 (maintainability), Playwright best practices |

The older rules of the static review are clean code too and stay as they were: names that
carry the test case (A004), a real assertion (A005), no sleeps (A003), no hardcoded address
(A007), one test per scenario (A006). The engineer is told all of this by the
`clean-test-code` skill, which shows a bad test and a good one, and by the clean code cards of
the knowledge base. ISO/IEC 25010 names the quality these rules protect: maintainability.

This is about the tests the agents generate. The pipeline's own code is linted with ruff,
configured in `pyproject.toml`.

**Steps for the QA.**

1. Read `skills/clean-test-code/SKILL.md` with the people who will maintain the tests. Change
   the examples to your product's pages and naming conventions.
2. Agree on the limits. `MAX_TEST_STATEMENTS` (30) is in `stages/verify.py`; `MAX_STEPS` (12)
   limits the scenario itself in `gherkin.py`. A long test usually means a long scenario: fix
   it at the design stage.
3. To add a rule (for example, "no magic numbers in assertions"): give it an id in
   `src/qa_audit/rules.py`, implement it in `_clean_code` in `stages/verify.py`, add a case to
   `tests/test_verifier.py` that breaks only that rule, add a row to the skill so the engineer
   knows, and list the id under `enforced_by` of the card it comes from.
4. To relax a rule, change it in the same places and say why in the commit. Do not let the
   engineer agent be the judge: the rules are code, and the agent cannot write them.
5. If the tests need a helper (a login step repeated in every test), add it as a fixture to
   the harness in `stages/automation.py`. The agent may not write helpers of its own.

**See it working.**

```
python -m qa_audit run specs/tessera-store.yaml --offline --inject unclean-test
```

Round 1 is rejected with C002, C003, C004 and C006 before a single test runs; round 2 is clean.
The findings are in `08-verification/round-1.json`.

### C. Test levels: API, integration and the backend's data

**What it is.** A requirement is tested where it lives. A rule the service enforces is checked
at the service; the screens are checked for what only a screen can show. Each requirement
lists its `levels`, and the design gate requires a scenario at each one.

| Level | Tag | In ISTQB terms | What a scenario shows | Executed by | Evidence per step |
|-------|-----|----------------|-----------------------|-------------|-------------------|
| `ui` | none | system testing, through the user interface | What a person sees and can do | `manual-executor` (model, real browser) | Screenshot and page snapshot |
| `api` | `@api` | component integration testing of an interface (the API contract) | The answer to a right request and to a wrong one | `api-executor` (code) | The request and the response |
| `integration` | `@integration` | component integration testing across service and database | What the service stored and triggered behind the answer: the backend's data and side effects | `integration-executor` (code) | The exchange, and each query with its row count |

"Backend" is not a level of its own here: the backend is what the `api` and `integration`
levels reach. The API level checks what it answers; the integration level checks what it did.

The sentences of the levels below the UI, from the same vocabulary file:

| Level | Kind | Sentence | Becomes in the automated test |
|-------|------|----------|-------------------------------|
| api, integration | When | `the client sets the request field "<field>" to "<text>"` | `api.set_field("<field>", ...)` |
| api, integration | When | `the client sends a "<method>" request to "<endpoint>"` | `api.send("<method>", "<endpoint>")` |
| api, integration | Then | `the response status should be "<expected>"` | `assert api.status == <expected>` |
| api, integration | Then | `the response field "<field>" should be "<expected>"` | `assert api.field("<field>") == ...` |
| integration | Then | `the "<table>" table should have "<expected>" rows where "<column>" is "<value>"` | `assert db.count("<table>", "<column>", ...) == <expected>` |

The actor is "the client", the system that calls the service. The rule about the third person
is the same at every level: never "I".

```gherkin
  @TC-010 @REQ-005 @AC-005-3 @integration
  Scenario: A customer registered through the API is stored and welcomed
    When the client sets the request field "name" to "{{fake.customer_name}}"
    And the client sets the request field "email" to "{{fake.customer_email}}"
    And the client sets the request field "phone" to "{{fake.customer_phone}}"
    And the client sends a "POST" request to "/api/customers"
    Then the response status should be "201"
    And the "customers" table should have "1" rows where "email" is "{{fake.customer_email}}"
    And the "email_outbox" table should have "1" rows where "recipient" is "{{fake.customer_email}}"
```

What changes below the UI, and what does not:

| Stage | UI level | API and integration levels |
|-------|----------|----------------------------|
| Execution | A model finds the element each step names | Code: the sentence already says which field, endpoint and value. No model call, no tokens, nothing to guess |
| Independent check | The checker re-judges from the snapshot and the screenshot | The same checker re-judges from the exchange or the query, blind to the executor's verdict |
| Bug candidate | Reproduced in a clean browser session, on video | Repeated from scratch with new data; the package carries the exchange, and says there is no video because there is no screen |
| Automation | Playwright, through the `page` fixture | The `api` and `db` fixtures of the harness; no browser is opened |
| Mutation check | The expected text is removed from the page | The response and the row count are withheld; the test must fail |
| Test data | Generated from the field catalog, deleted after the run | The same: request fields map to the catalog, rows carry the run tag |

**Steps for the QA.**

1. Declare the API contract in the spec, under `system_under_test.api.endpoints`: method, path
   and request fields of every endpoint a scenario may call. Nothing else can be called.
2. Map each request field to the entry of the field catalog that generates it
   (`email: customer_email`), or to `null` when its values are chosen by the scenario. A mapped
   field must be sent as its `{{fake.<name>}}` placeholder; only a `@negative` scenario may
   send an invalid value written by hand.
3. Give each requirement its `levels`. Ask where the rule is implemented: validation and
   business rules belong at `api`, what must be stored or triggered at `integration`, what the
   user sees at `ui`. One requirement can have more than one.
4. Write acceptance criteria that can be checked at that level: the status code and the exact
   error text for an API criterion; which table gets how many rows for an integration one.
5. Check `database.cleanup` again. An API scenario writes to the same tables as the screens,
   and anything it creates must carry the run tag in a declared column.
6. For anything the five sentences cannot say (a header, a query string, a token), add a
   sentence: a step in `skills/step-vocabulary/vocabulary.yaml` with its `levels`, its handling
   in `stages/service.py`, the matching method on the `api` fixture in `stages/automation.py`,
   and a test. Until it exists, the design gate rejects the scenario instead of letting an
   agent improvise.
7. Read `skills/service-test-design`, `service-evidence` and `service-automation` and adapt
   their examples to your API.

**See it working.**

```
python -m qa_audit run specs/tessera-store.yaml --offline
```

TC-008 and TC-009 run through the `api-executor`, TC-010 through the `integration-executor`.
Open `02-manual/TC-009/step-04.txt` for the refused request, `02-manual/TC-010/step-06.txt` for
the query, and the last three tests of `07-automation/round-1/test_scenarios.py`.

**Limits.** JSON over HTTP only, without authentication headers. Integration means API plus
database: a scenario cannot yet act on the UI and assert on the database. SQLite only. Other
test types (performance, security, accessibility, contract testing against an OpenAPI file)
are not executed by any agent: plan them as `@manual` or in their own tools.

### D. A knowledge base that learns from its runs, with the QA deciding every change

**What it is.** The first step, test design, decides the quality of everything after it. This
part is about giving the designer everything a good tester would be told, and about making the
next run better than the last one: what a run got right is kept as a pattern, what it got wrong
becomes a rule. Nothing in that loop is automatic. The pipeline proposes; a named person
approves, edits or rejects; and an approval takes effect only after it passes a check.

```mermaid
flowchart TD
    DOCS[/"QA's documents<br/>knowledge/product, knowledge/local"/] --> KB[(knowledge base<br/>cards, passages, examples,<br/>pitfalls, guardrails)]
    KB -- "hybrid retrieval<br/>words + embeddings" --> D[1. test-designer]
    KB -- guardrails --> DG{design-gate}
    D --> DG --> REST[execution, check, automation,<br/>triage, human review]
    REST --> OUT{{outcome of the run}}
    OUT -- "approved pull request" --> PE[proposal: example<br/>keep this pattern]
    OUT -- "gate finding, rejected bug candidate,<br/>changes requested" --> PP[proposal: pitfall<br/>do not repeat this]
    OUT -- "did the items given help?" --> PF[proposal: feedback<br/>re-weight the items]
    PE --> QA{{QA engineer<br/>approve, edit or reject}}
    PP --> QA
    PF --> QA
    QA -- "pitfall the gate missed" --> G[guardrail, written by the QA]
    QA -- approved --> CHK{regression check<br/>base loads, retrieval evaluation passes,<br/>guardrail catches the mistake and<br/>rejects nothing known to be good}
    G --> CHK
    CHK -- passes --> KB
    CHK -. fails .-> QA
    QA -. "every decision" .-> L[(ledger<br/>hash-chained)]
```

**What the designer is given for step 1.**

| Input | Where it comes from | Who owns it |
|-------|--------------------|-------------|
| Requirements, acceptance criteria, risk, techniques, levels | the spec | QA |
| What exists: pages, fields, buttons, links, endpoints, tables | field scout (UI and service inventory) | read from the system |
| Rule cards that fit each requirement | knowledge base, `rules/` | QA, from the standards |
| Passages of the product's documentation and business rules | knowledge base, `product/` and `local/` | QA |
| Approved examples for a similar requirement | knowledge base, `examples.yaml` | learned, approved by the QA |
| Known pitfalls for a similar requirement | knowledge base, `pitfalls.yaml` | learned, approved by the QA |
| The findings of the gate on its previous attempt | design gate, guardrails included | rules |

The knowledge base on disk:

```
knowledge/
  sources.yaml       the documents the rule cards cite
  rules/*.yaml       rule cards (ISTQB, ISO, clean code, your own)
  product/*.md       your product's documentation and business rules, versioned with the repo
  local/             licensed documents, never committed
  config.yaml        how the base is searched: embedder, weights, how many items of each kind
  examples.yaml      approved scenarios, the patterns to keep            (learned)
  pitfalls.yaml      mistakes not to repeat                              (learned)
  feedback.yaml      how often each item helped or failed                (learned)
  guardrails.yaml    checks added to the design gate after a mistake     (written by the QA)
  proposals/         what the last runs suggest, waiting for a decision
  ledger.jsonl       every decision: who, when, what, and the check it passed
```

**Embeddings.** Every item is embedded when the base is loaded, and so is the task of each
retrieval. The score of an item is 60% word match and 40% embedding similarity (both in
`config.yaml`), multiplied by its feedback weight. An example or a pitfall has a stricter bar:
it is shown only for a requirement whose embedding is at least 0.4 similar to the one it was
learned on (`learned_min_similarity`), so a pattern from one feature is not offered for another.

| Embedder | What it is | Finds | Cost and risk |
|----------|-----------|-------|---------------|
| `hashing` (default) | Built in. Words and their three-letter pieces hashed into 512 dimensions | The same words and forms of a word: "refunds" finds a document that only says "refunding" | None. No model, no network, the same result every time |
| `provider` | A real embedding model through litellm, cached in `knowledge/index.json` | Synonyms and paraphrases: "limit" finds "threshold" | One call per retrieval; results can change when the provider changes the model |

The built-in embedder is not a language model and does not understand meaning. It is there so
that the pipeline runs anywhere and a run can be reproduced. For a large or loosely worded
documentation, switch to `provider` and run the retrieval evaluation again.

**What a run teaches.**

| Proposal | Comes from | After the QA approves it |
|----------|-----------|--------------------------|
| `example` | A scenario that passed the gate, passed in execution, was confirmed by the blind check, automated and verified, in a run whose pull request a person approved | Shown to the designer, as the pattern to follow, for requirements similar to the one it was written for |
| `pitfall` | A finding of the design gate; a bug candidate the QA rejected as `test-error` or `requirement-unclear`; a pull request sent back with a comment | Shown to the designer before it writes scenarios for a similar requirement, with the rule that catches it |
| `feedback` | The first design round: every item given to the designer "helped" if the round was approved, and "failed" if a rule it enforces was broken anyway | The item moves up or down in later retrievals, by at most 20% |
| guardrail | Written by the QA from a pitfall that no gate rule catches | A new rule of the design gate, with its own id (`Q001`); the pitfall now names it |

A guardrail is a regular expression over the text of the steps, in one of two forms: `forbid`
(no step may match) and `require` (each listed requirement needs a scenario with a step that
matches). It is the part of the gate the QA can extend without writing Python.

**The checks before anything changes.**

- A run that fails the integrity check teaches nothing: `collect` refuses it.
- Examples come only from a run whose pull request a person approved.
- A decision needs a named person; an agent's name is refused. A rejection needs a comment.
- An approval is applied to a copy of the knowledge base first. The copy must load, and the
  retrieval evaluation (`evals/knowledge.yaml`) must still pass; otherwise the approval is
  refused and the proposal stays pending.
- A guardrail must match the scenario its pitfall was learned from, and must not reject any
  approved example or any known-good scenario set in `specs/`. Otherwise it is refused with
  the scenario it would have rejected.
- Every decision is appended to `knowledge/ledger.jsonl`, each entry carrying the hash of the
  one before. `learn status` reports an edited or removed entry.
- Each run records the hash of the knowledge base it used, and how many examples, pitfalls
  and guardrails it had, in its first audit event.

**Steps for the QA.**

1. Write the product's rules down. Create a file per area in `knowledge/product/` (Markdown or
   text): one topic per heading, the rule in plain sentences, the exact wording the product
   shows, and what is deliberately out of scope. The bundled
   `tessera-store-business-rules.md` is the model. This is what makes step 1 accurate: the
   designer cannot test a rule nobody wrote.
2. Check what the designer would receive for a requirement, before running anything:
   `python -m qa_audit knowledge search "<the requirement's title and criteria>"`. If the right
   passage is missing, the heading or the wording of the document is the first thing to fix.
3. Choose the embedder in `knowledge/config.yaml`. Keep `hashing` to start. To use a model,
   set `embedder: provider` and `model`, add the key to `.env`, run
   `python -m qa_audit knowledge index`, then `knowledge eval`.
4. After every run that reached a decision (triage done, pull request approved or sent back),
   collect what it teaches: `python -m qa_audit learn collect runs/<run id>`.
5. Read each proposal in `knowledge/proposals/`. Edit the `item` before approving: a pitfall
   drafted from a gate finding is mechanical, and one written in your words works better.
   Approve what should guide the designer, reject the rest with a reason.
6. Approve few examples, on purpose: one good scenario per kind of requirement teaches more
   than nine similar ones, and each one retrieved is paid for in tokens.
7. For a pitfall with no rule behind it (the list under `caught_by` is empty), decide whether
   it can be checked. If it can, add a guardrail from it with `learn guardrail --origin`. If
   the first pattern is refused, the message names the good scenario it would have rejected:
   narrow it.
8. For a mistake that needs more than a pattern (a missing technique, a wrong level), write a
   rule of the gate in Python, as described in section A, step 5.
9. Review the learned files like code: they are versioned, and a change to them belongs in a
   pull request. Delete an example when the product changed, and a pitfall when the skill or
   a gate rule made it unnecessary.
10. Add a case to `evals/knowledge.yaml` when an approved example or pitfall must be found for
    a given kind of requirement, so a later change cannot silently lose it.
11. Run `python -m qa_audit learn status` regularly: what is pending, which items keep failing
    (candidates for rewording or removal), and whether the ledger is intact.

**See it working.**

```
python -m qa_audit run specs/tessera-store.yaml --offline --inject missing-coverage
python -m qa_audit learn collect runs/<run id>
python -m qa_audit learn list
python -m qa_audit learn approve <proposal id> --qa "Your Name"
python -m qa_audit learn guardrail --pattern "should see \"(OK|Success)\"" --message "Assert the exact text the acceptance criterion states, never a generic OK" --qa "Your Name"
python -m qa_audit learn status
```

The first run is sent back by the gate once; `collect` turns the two findings into pitfall
proposals. After an approval, `knowledge search` returns the pitfall for the same requirement,
and the next run's designer receives it under `known_pitfalls`. The guardrail line adds a check
with no pitfall behind it; with `--origin PF-001` it is also tested against the scenario that
pitfall was learned from.

**Limits.** Proposals are drafted by rules, not by a model: the pipeline records what happened
and where, and the QA supplies the judgement and the wording. A guardrail is a pattern over
step text, so it can forbid or require a kind of step but cannot reason about a scenario.
Feedback is counted on the designer's first round only, and one run is one vote, so it takes
several runs to move an item. The loop changes the knowledge base; it never changes the
skills, the gate's code or the model routing, which stay manual. The `provider` embedder is
implemented and has not been run against a provider.

## What a run produces

```
runs/20261201-144542-e446/
  00-intake/                        spec.yaml, model-routing.yaml (the rules this run was held to),
                                    db-baseline.json, ui-inventory.json, service-inventory.json (API contract
                                    and database schema), knowledge.json (the rule cards as used),
                                    field-coverage.json, field-proposals.yaml (if gaps)
  01-design/round-1/                feature.feature, review.json (gate verdict and findings)
  02-manual/TC-001/                 execution.json, step-01.png, step-01.txt, ... per step (UI scenario)
  02-manual/TC-008/                 execution.json, step-01.txt, ... the HTTP exchange or the database query
                                    of each step (API and integration scenarios; no screenshots)
  03-check/TC-001.json              the independent judgement of each expected result
  04-report/                        test-report.md, test-report.json
  05-bugs/BUG-001/                  reproduction.webm (video), report.md, scenario.feature,
                                    reproduction.json, evidence.png, evidence.txt, analysis.json, candidate.json
  06-gate/decisions.json            automate or not, per scenario, with the reason
  07-automation/round-1/            test_scenarios.py (agent), conftest.py + pytest.ini (harness)
  08-verification/                  round-1.json, one JUnit XML per run and one for the mutation run
  09-cleanup/                       cleanup.json (rows created and deleted), audit.json (database verified)
  10-cost/                          cost-report.md, usage.json (every model call)
  11-pr/PR.md                       what the human reviews
  12-triage/                        BUG-001.json (the QA's decision), BUG-001-ticket.md (if confirmed),
                                    BUG-001-lesson.yaml (if rejected as a test or requirement problem)
  13-review/decision.json           the human decision on the pull request
  audit.jsonl                       every event, hash-chained, with the SHA-256 of every file above
  summary.json
```

A real run is in [docs/sample-run](docs/sample-run): the [pull request](docs/sample-run/PR.md),
the [test report](docs/sample-run/test-report.md), the bug package
([report](docs/sample-run/BUG-001-report.md), [video](docs/sample-run/BUG-001-reproduction.webm),
[scenario](docs/sample-run/BUG-001-scenario.feature)) and the [ticket](docs/sample-run/BUG-001-ticket.md)
created when it was confirmed, the [UI inventory](docs/sample-run/ui-inventory.json), the
[service inventory](docs/sample-run/service-inventory.json), an
[API exchange](docs/sample-run/TC-009-api-exchange.txt) and a
[database query](docs/sample-run/TC-010-database-query.txt) kept as evidence, the
[knowledge base as used](docs/sample-run/knowledge.json), the
[generated tests](docs/sample-run/test_scenarios.py), the
[cost report](docs/sample-run/cost-report.md) and the [cleanup audit](docs/sample-run/cleanup-audit.json).

## When a scenario fails: from suspicion to ticket

A failed scenario is not a bug yet. The product may be wrong, but so may the scenario, the
requirement or the environment, and a tracker full of tickets that turn out to be test errors
costs more than it saves. So the agents never file anything. They prepare the case, and a QA
engineer decides.

```mermaid
flowchart LR
    F[Scenario fails and the<br/>blind checker confirms it] --> RP[bug-reproducer<br/>replays the recorded steps<br/>in a clean session, on video]
    RP --> CK{execution-checker<br/>judges the new evidence}
    CK --> AN[bug-analyst<br/>what kind of problem<br/>this looks like]
    AN --> PK[/Triage package<br/>video + report + scenario/]
    PK --> QA{QA engineer:<br/>is it really a bug?}
    QA -- confirm --> TK[ticket-writer<br/>ticket ready to file]
    QA -- reject, with a reason --> NT[No ticket.<br/>The scenario or the<br/>requirement gets corrected]
    TK --> RV([pull request review can proceed])
    NT --> RV
```

What the QA receives for each candidate, in `05-bugs/BUG-001/`:

| File | What it is | Produced by |
|------|------------|-------------|
| `reproduction.webm` | Video of the failure happening again, from a fresh browser session with new test data, slowed down enough to follow | `bug-reproducer`, by replaying the recorded actions |
| `report.md` | One page to decide from: what to watch, the scenario, expected (the acceptance criterion), actual, the reproduction log, the analyst's assessment, steps to reproduce by hand, and the two commands | `bug-reproducer` assembles it |
| `scenario.feature` | The failing scenario alone, as a feature file that can be run again | `bug-reproducer` |
| `reproduction.json`, `evidence.png`, `evidence.txt` | The outcome of the replay and what the page showed at the failing step | `bug-reproducer`; the outcome is judged by `execution-checker` |
| `analysis.json` | Suggested title, summary, classification, confidence and questions to check | `bug-analyst` (LLM) |

Three things keep the package trustworthy:

- **"Reproduced" is not an opinion.** The reproducer replays the exact actions from the
  execution record, and the independent checker judges the new evidence. The outcome is
  `REPRODUCED`, `NOT_REPRODUCED` (treat as intermittent) or `REPLAY_FAILED`.
- **Facts and the model's view are separated.** Everything in the report up to the section
  "Analyst's assessment" is computed from the execution and the evidence. The assessment is
  labelled as a hypothesis, and if the analyst gives no valid answer the package is produced
  without it.
- **The analyst classifies, it does not decide.** Its classification is one of
  `PRODUCT_DEFECT`, `TEST_OR_SCENARIO_ERROR`, `REQUIREMENT_AMBIGUITY` or `ENVIRONMENT_OR_DATA`,
  and its prompt tells it to compare the scenario with the acceptance criterion first.

The QA's decision:

```
python -m qa_audit triage runs/<run id> BUG-001 --confirm --qa "Your Name" --severity High --comment "Off by one at the threshold."
python -m qa_audit triage runs/<run id> BUG-001 --reject --reason test-error --qa "Your Name" --comment "The threshold changed to 150; the scenario is out of date."
```

| Decision | Requires | What happens |
|----------|----------|--------------|
| `--confirm` | A named person. Severity is optional and defaults to the one suggested from the requirement's risk | The decision is recorded in the audit trail and `12-triage/BUG-001-ticket.md` is written: title, severity, labels, steps to reproduce, expected, actual, links to the video and the evidence |
| `--reject --reason not-a-bug` | A comment explaining why | No ticket. The behaviour is accepted as intended |
| `--reject --reason test-error` | A comment | No ticket. The scenario is wrong and has to be corrected |
| `--reject --reason requirement-unclear` | A comment | No ticket. The requirement goes back to its owner |
| `--reject --reason environment` | A comment | No ticket. The failure came from data or infrastructure |
| `--reject --reason duplicate` | A comment naming the existing ticket | No ticket |

Either way the scenario stays out of automation (`SUSPECTED_BUG`) until the cause is fixed and
the run is repeated. Triage is refused for an agent's name, for a run that fails the integrity
check, and for a candidate that already has a decision. The pull request cannot be approved
while any candidate is untriaged.

The ticket is a Markdown file, not an entry in a tracker: the pipeline does not hold tracker
credentials. The command prints how to file it, for example with `gh issue create --body-file`.

## What happens when an agent gets it wrong

The bundled system under test has one seeded defect: the requirement says orders of 100.00 or
more ship free, the page charges shipping at exactly 100.00. On top of that, the offline mode
can make an agent misbehave. These are real runs:

| Situation | Control that catches it | Outcome |
|-----------|------------------------|---------|
| The product is wrong (seeded boundary defect) | Manual execution, confirmed by the blind check, then reproduced on video | `BUG-001` packaged for triage; TC-005 is held back from automation (`SUSPECTED_BUG`); a ticket exists only after a QA confirms |
| A failure does not happen again in a clean session | Bug reproducer, judged by the checker | The candidate is marked `NOT_REPRODUCED` and the analyst is told not to call it a product defect with confidence |
| The bug analyst returns nothing usable | Output validation | The package is produced without the assessment; video, report and scenario are complete without it |
| Someone tries to approve the pull request with an undecided bug candidate | Review gate | `review` is refused until every candidate is confirmed or rejected |
| A scenario is written in the first person ("I click") | Design gate, rule G013 | Round rejected; the designer rewrites it as "the user clicks" |
| Designer leaves an acceptance criterion untested (`--inject missing-coverage`) | Design gate, rule G011 | Round 1 rejected, designer revises with the findings, round 2 approved |
| Executor reports a failing check as passed (`--inject false-pass`) | Execution checker disagrees from the evidence | TC-005 becomes `DISPUTED`, goes to "needs human attention", is not automated |
| Engineer writes tests with no assertions (`--inject weak-test`) | Static review, rule A005 (and C005, for the tests left identical), before anything is executed | Round 1 rejected without being run, round 2 verified |
| A table that tests write to is missing from the cleanup rules | Cleanup auditor, read-only search for the run tag | Run ends `BLOCKED` naming the table and the rows left; no pull request |
| The system has an input the field catalog does not mention | Field scout | A proposed entry is written for the QA and listed in the pull request; the agents cannot use the field until it is catalogued |
| A scenario types a hand-written email into a generated field | Design gate, rule G012 | Round rejected; the designer must use the `{{fake.…}}` placeholder |
| The model budget is reached | Per-call budget guard, then the cost auditor | Further calls are refused and the run ends `BLOCKED` |
| A step is free text, or two actions in one sentence | Design gate, rule G014 | Round rejected with the list of allowed sentences |
| A scenario names a button the page does not have | Design gate, rule G015, against the UI inventory | Round rejected with the names that do exist |
| The boundary values of a requirement are not all tested | Design gate, rule G016 | Round rejected naming the missing value |
| The element a step needs is not on the page | The executor answers "cannot" instead of clicking something else | The scenario is `BLOCKED` with the reason; nothing wrong is clicked |
| Generated tests assert something that is always true (`--inject vacuous-test`) | Mutation check, rule A011 | Round rejected after three green runs; round 2 verified |
| The API accepts a request it must refuse (a broken copy of the service, in the tests) | API executor, confirmed by the blind check, then repeated from scratch | A bug candidate with the HTTP exchange instead of a video; the scenario is held back from automation |
| A scenario calls an endpoint that is not in the API contract, or names a table that does not exist | Design gate, rule G020 | Round rejected with the endpoints, fields, tables and columns that do exist |
| An `@api` scenario opens a page, or a requirement's declared level has no scenario | Design gate, rules G018 and G019 | Round rejected naming the level |
| A high-risk requirement is tested on its happy path only | Design gate, rule G021 | Round rejected asking for a scenario with a technique |
| The engineer leaves a branch, a `print`, a CSS selector and unused fixtures (`--inject unclean-test`) | Clean code review, rules C002, C003, C004 and C006, before anything is executed | Round 1 rejected without being run, round 2 verified |
| A rule card cites a source that is not registered, or a gate rule that does not exist | Knowledge loader | The run does not start |
| The designer repeats a mistake the QA turned into a guardrail | Design gate, the guardrail's own rule (`Q001`) | Round rejected with the QA's message and the step that matched |
| An agent's name is given as the approver of a proposal, or a guardrail is added without a name | Learning loop | Refused; nothing changes |
| An approved proposal would break the knowledge base or lower its retrieval below the threshold | Regression check on a copy | Refused; the proposal stays pending |
| A new guardrail does not catch the mistake it comes from, or would reject a known-good scenario | Guardrail test | Refused, naming the scenario |
| Someone edits the ledger of decisions, or learns from a run that was changed | Hash chain of the ledger; integrity check of the run | `learn status` reports it; `learn collect` refuses the run |
| A skill is missing, unused or malformed | Skill loader | The run does not start |
| An agent is worse than its threshold on the evaluation set | `python -m qa_audit eval` | Exit code 1, with the failed cases and what the agent answered |
| An agent needs retries or revision rounds | Cost auditor | The rework cost is reported and the agent gets a `REVIEW` recommendation |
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
approved. It is also refused while a bug candidate is waiting for triage. Triage has the same
protections: a named person, an intact run, one decision per candidate, and the hash of the
report that was read.

**Spending.** Before every model call the run's cost so far is compared with the budget in
the routing file. At the budget, calls are refused with `guardrail.budget_exceeded`, and the
cost auditor ends the run `BLOCKED` so that it cannot look complete.

**Data hygiene.** Values typed into the system come from the QA's field catalog, not from a
model and not from a database, and carry the run tag. The janitor deletes by that tag, and a
separate, read-only auditor checks that the database is back to its baseline. This runs on
blocked runs too.

**Failing closed.** When a layer gives up, the stage is marked `run.blocked` with the reason,
the graph goes straight to the end, and the run finishes `BLOCKED`. Later stages do not run on
unchecked work, and a blocked run cannot be approved.

**Changing a guardrail.** Rules live in code, are versioned with the repo, and each one has a
test that breaks only that rule. Loosening a rule means changing its test too, which shows up
in code review. The limits a run used are in its first audit event.

The full catalog, with where each control is enforced and the test that proves it, is in
[docs/controls.md](docs/controls.md).

## Status

Verified, with 194 tests passing:

- the complete pipeline in offline mode: a real Chromium, a real SQLite database behind the
  system under test, real screenshots and snapshots, real pytest runs of the generated tests,
  and every situation in the table above
- every lint rule of the design gate and every rule of the static review
- the audit trail: tampering, deletion, unrecorded files, write permissions, write-once, redaction
- skills: the bundled set loads, every broken variant is rejected, the vocabulary is the only
  definition of a step; the skills and the UI inventory of each run are on record
- the design gate's new rules: vocabulary (G014), elements that exist (G015), boundary values
  (G016), required techniques (G017)
- evaluation sets: every agent measured offline, the weak one reported below threshold, an
  agent trialled on another tier
- the checker receives the screenshot only on a tier declared able to see; lessons reach only
  the agent they name and only after approval; the mutation check kills every real test and
  rejects vacuous ones
- bug candidates: a real WebM video of the reproduction, the standalone scenario, the report
  with facts before the model's assessment; confirm creates a ticket, reject needs a reason and
  creates none; no review while a candidate is untriaged
- test data: generated values are reproducible and tagged; after a run the database holds only
  what it held before; an undeclared table blocks the run; a blocked run still cleans up
- cost: every call is metered and attributed to the model the routing file assigns; totals,
  baseline, rework and the three recommendations; the budget guard
- the human review: refused for agents, for blocked runs, for tampered runs and for a second decision
- test levels: API and integration scenarios executed over a real HTTP server and a real
  database, checked blind, automated with the `api` and `db` fixtures and mutated by
  withholding the response; a failure below the UI packaged with its exchange; the level
  rules of the gate (G018 to G021)
- clean code: each of the six rules catches its violation, and a run with an unclean test is
  sent back before anything is executed
- the knowledge base: every card cites a registered source and only real gate rules; broken
  cards stop the run; retrieval gives each agent only its own cards and is measured at 100%
  recall on 15 tasks; local documents are cut into passages; a run records the base and
  every retrieval
- hybrid retrieval: the built-in embedder is deterministic and brings forms of a word
  together; a document is found by similarity when it shares no exact word with the task;
  the product documentation reaches the designer and not the engineer
- the learning loop, end to end on real runs: gate findings and a rejected bug candidate
  become pitfall proposals, the scenarios of an approved pull request become example
  proposals, the first design round becomes feedback; nothing changes before a person
  decides; an approved pitfall and example reach the designer of the next run; a guardrail
  written from a pitfall is refused when it misses the mistake or hits a good scenario, and
  once accepted it blocks the repeated mistake at the gate; the ledger detects an edit

Not verified yet:

- The four LLM agents with a real model. Offline mode replaces them with scripted stand-ins
  that follow fixed rules, so the runs above prove that the process, the controls and the
  evidence chain work. They do not show how well a model designs scenarios, judges a page or
  writes tests. The prompts and the output validation for that are in place and have not been
  run against a provider.
- Real token counts and real prices. Offline, tokens are estimated at four characters per
  token, and the prices in the bundled routing file are illustrative. The cost figures in this
  README show how the report works, not what a run costs.
- What the vision changes in practice. The screenshot is sent and recorded, but the offline
  stand-in cannot see, so no test shows a visual defect being caught.
- The skills as prompts. They are the instructions a real model would get, and they have been
  exercised only through the stand-in, which ignores them.
- The rule cards against the standards. Section numbers and titles of the ISTQB syllabi were
  compared with the published PDFs, and the ISO clause titles with the publisher's previews;
  the body of the ISO standards was not read, the Clean Code chapter numbers were written from
  memory, and no card has been signed by a person. `knowledge/sources.yaml` records this per
  source. Treat every card as a draft until someone reviews it.
- Whether a model follows the cards. They are in the prompt; the stand-in does not read them.
  What is verified is that the right cards are retrieved and that the gates enforce the rules
  they are linked to.
- Retrieval on your requirements. The evaluation set was written together with the cards, so
  100% says the mechanism works, not that your wording will find the right card. The built-in
  embedder matches forms of a word, not synonyms; a synonym is found only if it is in an
  item's keywords or if a provider model is configured.
- The provider embedder. It is implemented through litellm and was never run: no key on the
  machine this was built on.
- Whether the examples and pitfalls make a model design better. They reach the prompt, and
  the stand-in does not read them. What is verified is the loop around them: what is
  proposed, that a person decides, the checks, and that the next run is given the result.
- PDF ingestion of local documents: the code path needs `pypdf` and was not run.
- Databases other than SQLite.
- Filing the ticket in a real tracker. The ticket is written as a file; nothing is sent anywhere.

## Quickstart

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
playwright install chromium
pytest
```

The end-to-end file runs the whole pipeline once per test, in a real browser, and takes about
sixteen minutes. `pytest --ignore=tests/test_pipeline_e2e.py` runs everything else in seconds.

Run the pipeline without an API key:

```
python -m qa_audit run specs/tessera-store.yaml --offline
python -m qa_audit run specs/tessera-store.yaml --offline --inject false-pass --inject weak-test
python -m qa_audit run specs/tessera-store.yaml --offline --inject unclean-test
```

Check the knowledge base, search it as an agent would and measure its retrieval:

```
python -m qa_audit knowledge check
python -m qa_audit knowledge search "an order above the limit is refused" --agent test-designer
python -m qa_audit knowledge eval
```

Check a run, triage its bug candidates and record the review (the run id is printed at the end of `run`):

```
python -m qa_audit verify runs/<run id>
python -m qa_audit triage runs/<run id> BUG-001 --confirm --qa "Your Name"
python -m qa_audit lesson runs/<run id> BUG-001 --approve --qa "Your Name"     # after a rejection
```

Measure the agents on the evaluation sets:

```
python -m qa_audit eval --offline
python -m qa_audit eval --agent execution-checker --tier economy
python -m qa_audit review runs/<run id> --approve --reviewer "Your Name"
python -m qa_audit review runs/<run id> --request-changes --reviewer "Your Name" --comment "TC-002 should also check the field is cleared"
```

Run it with a model:

```
copy .env.example .env
python -m qa_audit run specs/tessera-store.yaml
```

Add to `.env` the API key of every provider that `config/model-routing.yaml` routes to, and put
your real prices in that file. Use `--routing` to try another routing file.

See the generated field values on their own:

```
python -m qa_audit.fakedata specs/tessera-store.fields.yaml --tag qademo
```

## Design notes

- **A failure is a suspicion until a person says otherwise.** Agents reproduce, record and
  explain; they do not file tickets. The QA sees a video and one page, and decides in minutes.
- **What an agent knows is a file.** Skills are Markdown, versioned, reviewed and hashed into
  every run. Changing how an agent behaves is a pull request, not a code change.
- **Measured, not assumed.** Each agent has an evaluation set and a threshold. A cheaper model
  or a reworded skill is accepted because its score held, not because it looked fine once.
- **A green test has to be seen red.** Generated tests are only trusted after the expected
  result was removed and they failed.
- **Scenarios are about the user.** Steps are in the third person and describe what the user
  does and sees, so they read as behaviour of the product, not as a tester's diary.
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
- **Test data is generated, tagged and removed.** Agents never read the database for values
  and never invent personal data. What a run creates is identifiable by its tag, deleted by
  one actor and verified gone by another.
- **The cheapest model that passes the controls.** Routing is a written decision per agent, and
  because every output is validated and independently checked, trying a cheaper tier is safe:
  if quality drops, a gate says so and the cost report shows the rework.
- **Fail closed, with bounds.** Every loop has a limit. When a limit is hit the run stops as
  `BLOCKED` instead of continuing with unchecked work.
- **The last decision is a person's.** The pipeline ends at `AWAITING_HUMAN_REVIEW`. Approval
  is a separate command that first checks the run's integrity.

## Roadmap

- [x] Staged pipeline in LangGraph with parallel execution and two bounded revision loops
- [x] Hash-chained audit trail, write permissions per actor, write-once artifacts, integrity check
- [x] Design gate, blind execution check, automation gate, static review and flake runs
- [x] Offline mode with failure injection, and a system under test with a seeded defect
- [x] Field catalog, fake field generator and field scout
- [x] Test data cleanup with an independent, read-only audit against a pre-run baseline
- [x] Model routing per agent, metered calls, run budget, cost report with recommendations
- [x] Bug candidates: reproduction on video, triage package, QA triage, ticket on confirmation
- [x] Skills as versioned files, one step vocabulary, UI inventory, evaluation sets, test design techniques in the gate, checker with vision, lessons from triage, mutation check
- [x] Test levels below the UI: API and integration executors, service evidence, `api` and `db` fixtures, mutation by withholding the response
- [x] Knowledge base of rule cards (ISTQB, ISO 29119, ISO 25010, clean code) with deterministic retrieval, links to gate rules and its own evaluation
- [x] Clean code review of the generated tests (C001 to C006)
- [x] Hybrid retrieval with embeddings, product documentation as passages, and a learning loop: examples, pitfalls, feedback and QA-written guardrails, each approved by a person and checked before it takes effect
- [ ] Run the provider embedder and a reranker, compared with the built-in one on the same evaluation set
- [ ] Proposals drafted by a model (the wording of a pitfall, a first guardrail pattern), still decided by the QA and still tested
- [ ] Guardrails beyond patterns: conditions on tags, levels and expected values
- [ ] Learning for the other agents: disputed results for the executor, rejected rounds for the engineer
- [ ] Retire proposals: suggest removing an item that keeps failing
- [ ] A reviewed-cards-only mode: refuse to give an agent a card nobody signed
- [ ] Import the API contract from an OpenAPI file, and contract tests against it
- [ ] Authentication, headers and query strings in the API sentences
- [ ] Integration scenarios that act on the UI and assert on the database
- [ ] Non-functional test types: performance, security and accessibility, each with its own executor
- [ ] Prompt caching for the per-step calls of the executor, which resend the same skills every time
- [ ] Evaluation cases with screenshots, to measure what the vision adds
- [ ] UI inventory that follows flows, to cover elements that appear only after an action
- [ ] Lessons for the other agents (a disputed result as a lesson for the executor)
- [ ] Mutation of URL and absence assertions
- [ ] Tracker adapters (Jira, GitHub Issues) that file the confirmed ticket and attach the video
- [ ] Reproduce disputed results too, so the QA settles them with a video instead of two opinions
- [ ] Rerun a single `scenario.feature` after a fix, to close the ticket with evidence
- [ ] Cost trend across runs, so a tier change is judged on several runs instead of one
- [ ] Negative-value variants in the field catalog (invalid email, too-long name) for validation scenarios
- [ ] Cleanup for the automated suite when it runs outside the pipeline (a session fixture using the same rules)
- [ ] Databases other than SQLite
- [ ] Measure the LLM agents with a real model: scenario quality, checker agreement rate, first-round pass rate of generated tests
- [ ] Open the pull request for real (branch, commit of the tests, `gh pr create` as draft) and read the decision back from the review
- [ ] Hosted systems under test (a `base_url` and an allowlist instead of a local directory)
- [ ] Sign the audit head, so the trail is protected against someone who can rewrite the whole file
# qa-audit-pipeline
# qa-audit-pipeline
# qa-audit-pipeline
# qa-audit-pipeline
# qa-audit-pipeline
