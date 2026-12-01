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
    DG -- approved --> E3[2. manual-executor<br/>TC-...]
    E1 --> C[3. execution-checker<br/>blind re-judgement from evidence]
    E2 --> C
    E3 --> C
    C --> R[4. test-reporter<br/>report, bug candidates, coverage]
    R --> BG[5. bug-reproducer + bug-analyst<br/>video, report and scenario<br/>for each failed scenario]
    BG --> G{6. automation-gate<br/>policy per scenario}
    G -- eligible --> A[7. automation-engineer<br/>pytest + Playwright]
    A --> V{8. automation-verifier<br/>static review, then 3 runs}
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
| 1 | `test-designer` | LLM | Writes Gherkin scenarios from the requirements, with boundary values | `design-gate` |
|   | `design-gate` | rules | Lints the Gherkin; requires every acceptance criterion to be covered | |
| 2 | `manual-executor` | LLM | Executes one scenario step by step in a real browser, saving a screenshot and a page snapshot per step. One instance per scenario, in parallel | `execution-checker` |
| 3 | `execution-checker` | LLM | Re-judges every expected result from the evidence alone, without seeing the executor's verdict | |
| 4 | `test-reporter` | rules | Computes the test report, the list of bug candidates and requirement coverage | human |
| 5 | `bug-reproducer` | rules | Replays each failed scenario in a clean browser session, recording a video, and assembles the triage package | `execution-checker` judges the reproduction |
|   | `bug-analyst` | LLM | Writes an assessment of each candidate: what kind of problem it looks like, and what to check | `qa-triage` |
| 6 | `automation-gate` | rules | Decides per scenario whether automation may start, with a reason code | human |
| 7 | `automation-engineer` | LLM | Writes the automated tests from the actions that were really performed | `automation-verifier` |
| 8 | `automation-verifier` | rules | Statically reviews the generated code, then runs it three times in a row | |
| 9 | `test-data-janitor` | rules | Deletes from the database the rows this run created | `cleanup-auditor` |
|   | `cleanup-auditor` | rules | Checks through a read-only connection that nothing from the run is left and every table is back to its size | |
| 10 | `cost-auditor` | rules | Reports tokens and cost per agent, what the routing saved, what was spent on rework, and which tier to trial | human |
| 11 | `pr-builder` | rules | Assembles the pull request description: results, traceability, bug candidates, cleanup, cost, checklist | human |
| 12 | `qa-triage` | a person | Watches the video, reads the report and decides whether each bug candidate is a real bug | |
|    | `ticket-writer` | rules | Writes the ticket for a candidate the QA confirmed | |
| 13 | `human-reviewer` | a person | Reviews the pull request and records the decision | |

Five agents use a model, each on the model the QA assigned to it in `config/model-routing.yaml`. The rest are deterministic on purpose: a report, a gate or a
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
        R8[Field catalog for<br/>generated test data]
        R9[Model routing,<br/>prices and budget]
        R10[Database cleanup rules]
        R11[Loop limits]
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
| 8 | Loop limits, flake runs, parallelism | `.env` | every stage | recorded in the first audit event |
| 9 | Field catalog: every input of the system and how its test value is generated | `specs/<feature>.fields.yaml` | fake field generator, field scout, design gate | `fakedata.load_catalog`, design gate G010/G012 |
| 10 | Which model each agent uses, prices and the run budget | `config/model-routing.yaml` | every model call, cost auditor | `routing.load_routing`, refuses an incomplete file |
| 11 | Which tables hold test data and how to recognise it | `database.cleanup` in the spec | janitor, cleanup auditor | cleanup auditor, read-only, against the pre-run baseline |
| 12 | A known-good scenario set for a dry run (optional) | `specs/<feature>.offline.feature` | offline mode | the dry run itself |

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
into code), and they are written into the designer's prompt in `stages/design.py`.

| Kind | Sentence | Becomes in the automated test |
|------|----------|-------------------------------|
| Given / When | `the user is on the "<page name>" page` | `page.goto(f"{base_url}/...")` |
| Given / When | `the user types "<text>" into the "<field label>" field` | `page.get_by_label(...).fill(...)` |
| Given / When | `the user clicks the "<visible name>" button` (or link) | `page.get_by_role(...).click()` |
| Then | `the user should see "<text>"` | `expect(page.get_by_text(...)).to_be_visible()` |
| Then | `the user should not see "<text>"` | `expect(...).not_to_be_visible()` |
| Then | `the URL should contain "<text>"` | `expect(page).to_have_url(re.compile(...))` |

Steps are always written in the third person, about the user: "the user clicks", never
"I click". A scenario describes behaviour of the product from the user's side, not the
tester's own actions, and it has to read the same whoever executes it. Rule G013 rejects a
step that contains "I", "my", "me", "we" or "our" outside a quoted value.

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
| G012 | A step types a hand-written value into a field the catalog says is generated |
| G013 | A step is written in the first person ("I click") instead of the third ("the user clicks") |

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

| Agent | Tier | Calls | Cost | Share | Recommendation |
|-------|------|-------|------|-------|----------------|
| test-designer | premium | 1 | $0.0548 | 53% | DOWNGRADE CANDIDATE |
| manual-executor | economy | 29 | $0.0142 | 14% | KEEP |
| execution-checker | standard | 9 | $0.0088 | 8% | DOWNGRADE CANDIDATE |
| bug-analyst | standard | 1 | $0.0047 | 5% | DOWNGRADE CANDIDATE |
| automation-engineer | standard | 1 | $0.0211 | 20% | DOWNGRADE CANDIDATE |

41 calls, $0.1036, 77% less than the same calls with every agent on the premium tier.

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
- [ ] Gate rules, automation policy and static review rules have been read and agreed by the team
- [ ] Any new fixture or import the tests need has been added to the harness by a person
- [ ] Loop limits are set in `.env`
- [ ] Every input of the system is in the field catalog or under `not_generated` with a reason (the field scout reports zero gaps)
- [ ] No scenario or test contains a hand-written name, email, phone or document
- [ ] Every LLM agent has a tier and a written reason in the routing file; the checker's model differs from the executor's
- [ ] Prices in the routing file are the real ones, and the run budget is set
- [ ] Every table a test can write to, side effects included, is declared under `database.cleanup`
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
| Decide whether each bug candidate is a real bug | owns | prepare the package | |
| File the ticket of a confirmed bug in the tracker | owns | write the ticket | |
| Settle disputed results | owns | | consulted |
| Approve or request changes on the pull request | | never | owns |
| Change a rule after a run, and rerun | owns | | informed |

## What a run produces

```
runs/20261201-111142-a157/
  00-intake/                        spec.yaml, model-routing.yaml (the rules this run was held to),
                                    db-baseline.json, field-coverage.json, field-proposals.yaml (if gaps)
  01-design/round-1/                feature.feature, review.json (gate verdict and findings)
  02-manual/TC-001/                 execution.json, step-01.png, step-01.txt, ... per step
  03-check/TC-001.json              the independent judgement of each expected result
  04-report/                        test-report.md, test-report.json
  05-bugs/BUG-001/                  reproduction.webm (video), report.md, scenario.feature,
                                    reproduction.json, evidence.png, evidence.txt, analysis.json, candidate.json
  06-gate/decisions.json            automate or not, per scenario, with the reason
  07-automation/round-1/            test_scenarios.py (agent), conftest.py + pytest.ini (harness)
  08-verification/                  round-1.json, one JUnit XML per run
  09-cleanup/                       cleanup.json (rows created and deleted), audit.json (database verified)
  10-cost/                          cost-report.md, usage.json (every model call)
  11-pr/PR.md                       what the human reviews
  12-triage/                        BUG-001.json (the QA's decision), BUG-001-ticket.md (if confirmed)
  13-review/decision.json           the human decision on the pull request
  audit.jsonl                       every event, hash-chained, with the SHA-256 of every file above
  summary.json
```

A real run is in [docs/sample-run](docs/sample-run): the [pull request](docs/sample-run/PR.md),
the [test report](docs/sample-run/test-report.md), the bug package
([report](docs/sample-run/BUG-001-report.md), [video](docs/sample-run/BUG-001-reproduction.webm),
[scenario](docs/sample-run/BUG-001-scenario.feature)) and the [ticket](docs/sample-run/BUG-001-ticket.md)
created when it was confirmed, the [generated tests](docs/sample-run/test_scenarios.py), the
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
| Engineer writes tests with no assertions (`--inject weak-test`) | Static review, rule A005, before anything is executed | Round 1 rejected without being run, round 2 verified |
| A table that tests write to is missing from the cleanup rules | Cleanup auditor, read-only search for the run tag | Run ends `BLOCKED` naming the table and the rows left; no pull request |
| The system has an input the field catalog does not mention | Field scout | A proposed entry is written for the QA and listed in the pull request; the agents cannot use the field until it is catalogued |
| A scenario types a hand-written email into a generated field | Design gate, rule G012 | Round rejected; the designer must use the `{{fake.…}}` placeholder |
| The model budget is reached | Per-call budget guard, then the cost auditor | Further calls are refused and the run ends `BLOCKED` |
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

Verified, with 108 tests passing:

- the complete pipeline in offline mode: a real Chromium, a real SQLite database behind the
  system under test, real screenshots and snapshots, real pytest runs of the generated tests,
  and every situation in the table above
- every lint rule of the design gate and every rule of the static review
- the audit trail: tampering, deletion, unrecorded files, write permissions, write-once, redaction
- bug candidates: a real WebM video of the reproduction, the standalone scenario, the report
  with facts before the model's assessment; confirm creates a ticket, reject needs a reason and
  creates none; no review while a candidate is untriaged
- test data: generated values are reproducible and tagged; after a run the database holds only
  what it held before; an undeclared table blocks the run; a blocked run still cleans up
- cost: every call is metered and attributed to the model the routing file assigns; totals,
  baseline, rework and the three recommendations; the budget guard
- the human review: refused for agents, for blocked runs, for tampered runs and for a second decision

Not verified yet:

- The four LLM agents with a real model. Offline mode replaces them with scripted stand-ins
  that follow fixed rules, so the runs above prove that the process, the controls and the
  evidence chain work. They do not show how well a model designs scenarios, judges a page or
  writes tests. The prompts and the output validation for that are in place and have not been
  run against a provider.
- Real token counts and real prices. Offline, tokens are estimated at four characters per
  token, and the prices in the bundled routing file are illustrative. The cost figures in this
  README show how the report works, not what a run costs.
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

Run the pipeline without an API key:

```
python -m qa_audit run specs/tessera-store.yaml --offline
python -m qa_audit run specs/tessera-store.yaml --offline --inject false-pass --inject weak-test
```

Check a run, triage its bug candidates and record the review (the run id is printed at the end of `run`):

```
python -m qa_audit verify runs/<run id>
python -m qa_audit triage runs/<run id> BUG-001 --confirm --qa "Your Name"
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
- [ ] Tracker adapters (Jira, GitHub Issues) that file the confirmed ticket and attach the video
- [ ] Reproduce disputed results too, so the QA settles them with a video instead of two opinions
- [ ] Rerun a single `scenario.feature` after a fix, to close the ticket with evidence
- [ ] Cost trend across runs, so a tier change is judged on several runs instead of one
- [ ] Negative-value variants in the field catalog (invalid email, too-long name) for validation scenarios
- [ ] Cleanup for the automated suite when it runs outside the pipeline (a session fixture using the same rules)
- [ ] Databases other than SQLite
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
