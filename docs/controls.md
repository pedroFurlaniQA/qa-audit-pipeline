# Controls catalog

Every control in the pipeline: what risk it addresses, where it is enforced, and the test that
proves it works. Tests are in `tests/`; the end-to-end ones run a real browser.

## Process controls

| ID | Control | Risk it addresses | Enforced in | Proven by |
|----|---------|-------------------|-------------|-----------|
| C-01 | Requirement coverage: every acceptance criterion needs at least one scenario | A requirement ships untested | `gherkin.lint` (G011), `stages/design.py` | `test_uncovered_criterion_sends_the_designer_back` |
| C-02 | Traceability: every scenario carries a test case id, a requirement and its criteria | Results that cannot be tied to a requirement | `gherkin.lint` (G002, G004, G005) | `test_each_rule_catches_its_violation` (gherkin) |
| C-03 | Checkable expectations: every Then step states a quoted expected value | Scenarios that cannot fail | `gherkin.lint` (G008) | same |
| C-04 | Evidence per step: screenshot and page snapshot for every executed step | A result with nothing behind it | `stages/manual.py`, `stages/check.py` (`INVALID_EVIDENCE`) | `test_every_executed_step_has_evidence_and_the_run_is_intact` |
| C-05 | Independent, blind check of every expected result | An executor that is wrong, lenient or lying | `stages/check.py` | `test_false_pass_by_the_executor_is_disputed_and_not_automated` |
| C-06 | Computed reporting: reports contain no model-written statements | A report that says more than the evidence | `stages/report.py` | `test_normal_run_finds_the_seeded_defect_...` |
| C-07 | Automation entry criteria: only confirmed passes, with a reason code for every refusal | Automating behaviour that is wrong or unsettled | `stages/gate.py` | `test_automation_gate_policy` |
| C-08 | Static review before execution of generated code | Running unsafe or meaningless generated tests | `stages/verify.static_findings` (A001 to A008) | `test_each_rule_catches_its_violation` (verifier), `test_tests_without_assertions_are_rejected_before_being_run` |
| C-09 | Repeated execution: the suite must pass N consecutive runs | Flaky tests entering the suite | `stages/verify.py` (A009, A010) | `test_normal_run_...` (3 of 3 runs recorded) |
| C-10 | Human approval: the final decision is recorded by a named person | Agents approving their own work | `run.record_review`, `agents.py` | `test_human_review_is_recorded_once_and_only_on_an_intact_run` |

## Agent guardrails

| ID | Control | Risk it addresses | Enforced in | Proven by |
|----|---------|-------------------|-------------|-----------|
| G-01 | Output validation: every model reply is parsed against a schema; invalid replies are retried a bounded number of times | Malformed or free-form output flowing downstream | `context.Context.ask` | `test_run_blocks_when_the_model_is_unavailable` |
| G-02 | Bounded loops: design rounds, automation rounds, output attempts | Agents revising forever | `config.Settings`, `stages/design.py`, `stages/verify.py` | `test_run_blocks_when_a_revision_limit_is_reached` |
| G-03 | Fail closed: a stage that cannot pass its controls ends the run as `BLOCKED` | Unchecked work reaching the pull request | `graph.guarded`, `graph.finalize` | same |
| G-04 | Least privilege: each actor can only create files in its own area | An agent editing evidence, its own review or the harness | `audit.ArtifactStore.reserve`, `agents.py` | `test_an_agent_cannot_write_outside_its_area` |
| G-05 | Write-once artifacts | Results rewritten after the fact | `audit.ArtifactStore.reserve` | `test_artifacts_are_write_once` |
| G-06 | Separation of duties: produced work is reviewed by a different actor | Self-review | `agents.py` (`reviews`) | `test_separation_of_duties_in_the_registry` |
| G-07 | Secrets by reference: placeholders in scenarios and code, values resolved only by the harness, redaction in the trail and the evidence | Credentials in prompts, logs or generated code | `spec.Spec.resolve` / `redact`, `gherkin.lint` (G009), `verify` (A008) | `test_the_secret_never_reaches_a_prompt_or_the_run_directory` |
| G-08 | Network containment: the browser aborts every request outside the system under test; navigation is by page name only | An agent wandering off, or page content steering it elsewhere | `browser.Browser._guard`, `stages/manual._parser` | covered indirectly by the end-to-end runs; a direct test is on the roadmap |
| G-09 | Untrusted page content: prompts mark page text and evidence as data, not instructions | Prompt injection from the system under test | `stages/manual.SYSTEM`, `stages/check.SYSTEM` | not testable offline; to be measured with a real model |
| G-10 | Fixed harness: `conftest.py` and `pytest.ini` are written by the pipeline, with strict markers | Generated tests weakening their own environment | `stages/automation.py`, `agents.py` | `test_an_agent_cannot_write_outside_its_area` |

## Audit and integrity

| ID | Control | Risk it addresses | Enforced in | Proven by |
|----|---------|-------------------|-------------|-----------|
| A-01 | Hash-chained event log: each event includes the hash of the previous one | Events edited, removed or reordered | `audit.AuditLog.record`, `audit.verify_run` | `test_editing_an_event_breaks_the_chain`, `test_removing_an_event_breaks_the_chain` |
| A-02 | Artifact hashes: the SHA-256 of every file is recorded when it is written | Reports or evidence changed later | `audit.ArtifactStore.register` | `test_changing_an_artifact_after_the_fact_is_detected` |
| A-03 | Completeness: files that are missing or not in the trail are reported | Evidence removed or slipped in | `audit.verify_run` | `test_deleted_and_unrecorded_files_are_detected` |
| A-04 | Attributed events: only registered actors can log | Unattributable actions | `audit.AuditLog.record` | `test_unknown_actors_cannot_log` |
| A-05 | Integrity before sign-off: a review is refused on a run that fails verification, is blocked, or already has a decision | Approving something other than what was produced | `run.record_review` | `test_human_review_is_recorded_once_and_only_on_an_intact_run` |

## Known limits

- The hash chain detects changes to part of the trail. Someone who can rewrite the entire
  `audit.jsonl` and every artifact can produce a new consistent run. Signing the head, or
  publishing it somewhere the pipeline cannot write, closes that; it is on the roadmap.
- G-09 is a prompt-level control. It reduces the risk of prompt injection and does not remove it,
  which is why G-04, G-08 and C-05 exist: an agent that is steered by a page still cannot
  leave the system under test, write outside its area, or confirm its own result.
- The LLM agents have only been exercised through scripted stand-ins. See Status in the README.
