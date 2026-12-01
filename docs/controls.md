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
| C-11 | Field coverage: every input of the system is in the QA's field catalog or declared as not generated; gaps become proposals for the QA | Agents inventing data for fields nobody defined | `stages/intake.py` | `test_an_input_missing_from_the_catalog_is_proposed_to_the_qa_not_invented` |
| C-12 | Test data cleanup: rows created by the run are deleted on every path, including blocked runs | Generated records piling up in the database | `stages/cleanup.py` (`test-data-janitor`), `graph.py` (closing sequence) | `test_test_data_comes_from_the_catalog_and_is_gone_after_the_run`, `test_run_blocks_when_a_revision_limit_is_reached` |
| C-13 | Independent cleanup audit: a read-only search of every table for the run tag, and row counts against the pre-run baseline | A cleanup that reports success and leaves data behind, or misses a side-effect table | `stages/cleanup.py` (`cleanup-auditor`), `database.find_tagged` | `test_a_table_missing_from_the_cleanup_rules_blocks_the_run` |
| C-14 | Cost audit: tokens and cost per agent, savings against a baseline tier, rework, and a rule-based recommendation per agent | Paying for a stronger model than a task needs, or for retries nobody sees | `stages/cost.py` | `test_cost_audit_totals_baseline_and_recommendations`, `test_rework_and_disputes_show_up_in_the_cost_audit` |
| C-15 | Bug reproduction: every failed scenario is replayed from the recorded actions in a clean session, on video, and the outcome is judged by the independent checker | Tickets for one-off failures; "reproduced" being someone's opinion | `stages/bugs.reproduce` | `test_a_failed_scenario_is_packaged_for_triage_with_video_report_and_scenario` |
| C-16 | Human triage before any ticket: a bug candidate becomes a ticket only when a named QA engineer confirms it; a rejection needs a reason and a comment | Agents filing bugs that are test errors, unclear requirements or environment noise | `run.record_triage`, `agents.py` (`qa-triage`, `ticket-writer`) | `test_a_bug_candidate_becomes_a_ticket_only_when_a_qa_confirms_it`, `test_a_rejected_candidate_needs_a_reason_and_creates_no_ticket` |
| C-17 | No sign-off over an undecided bug: the pull request review is refused while a candidate is untriaged | Approving automation while a suspected bug is still open and unowned | `run.record_review` | `test_human_review_is_recorded_once_and_only_on_an_intact_run` |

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
| G-11 | Generated data only: values for catalogued fields come from the fake field generator; a hand-written value or an unknown placeholder is rejected | Real or model-invented personal data in scenarios, evidence and test code | `fakedata.py`, `gherkin.lint` (G010, G012) | `test_each_rule_catches_its_violation` (gherkin), `test_generated_values_follow_the_catalog_rules_and_carry_the_run_tag` |
| G-12 | Satisfiable catalog: every field rule is exercised when the catalog is loaded | A run failing halfway on an impossible rule | `fakedata.load_catalog` | `test_an_inconsistent_catalog_is_rejected_when_it_is_loaded` |
| G-13 | Explicit routing: every LLM agent has a tier and a written reason; an incomplete routing file stops the run before it starts | An agent silently running on a default, usually the most expensive, model | `routing.load_routing`, `context.Context.ask` | `test_an_incomplete_routing_file_is_rejected`, `test_every_model_call_is_metered_and_costed_by_agent` |
| G-14 | Run budget: the cost so far is checked before every model call; at the budget further calls are refused and the run ends `BLOCKED` | A loop or a large spec spending without limit | `context.Context.ask`, `stages/cost.py` | `test_run_blocks_when_the_budget_is_spent` |
| G-15 | Scoped deletion: the janitor deletes only rows carrying this run's tag, only in declared tables, with table and column names validated | Cleanup deleting pre-existing data, another run's data, or running injected SQL | `database.delete_tagged` | `test_cleanup_deletes_only_this_runs_rows_in_the_declared_tables`, `test_cleanup_rules_cannot_carry_sql` |
| G-16 | Third-person scenarios: a step containing "I", "my", "me", "we" or "our" outside a quoted value is rejected | Scenarios written as a tester's actions instead of the user's behaviour | `gherkin.lint` (G013) | `test_each_rule_catches_its_violation` (gherkin), `test_first_person_words_inside_a_quoted_value_are_allowed` |
| G-17 | Facts before the model's view: the bug report is computed from the execution and the evidence; the analyst's assessment is a separate, labelled section, validated against a schema, and optional | A model's guess being read as a finding, or a missing assessment blocking triage | `stages/bugs.py` (`_report`, `_parse`, `analyse`) | `test_a_failed_scenario_is_packaged_for_triage_with_video_report_and_scenario`, `test_the_triage_package_survives_an_analyst_that_gives_no_valid_answer` |

## Audit and integrity

| ID | Control | Risk it addresses | Enforced in | Proven by |
|----|---------|-------------------|-------------|-----------|
| A-01 | Hash-chained event log: each event includes the hash of the previous one | Events edited, removed or reordered | `audit.AuditLog.record`, `audit.verify_run` | `test_editing_an_event_breaks_the_chain`, `test_removing_an_event_breaks_the_chain` |
| A-02 | Artifact hashes: the SHA-256 of every file is recorded when it is written | Reports or evidence changed later | `audit.ArtifactStore.register` | `test_changing_an_artifact_after_the_fact_is_detected` |
| A-03 | Completeness: files that are missing or not in the trail are reported | Evidence removed or slipped in | `audit.verify_run` | `test_deleted_and_unrecorded_files_are_detected` |
| A-04 | Attributed events: only registered actors can log | Unattributable actions | `audit.AuditLog.record` | `test_unknown_actors_cannot_log` |
| A-05 | Integrity before sign-off: a review is refused on a run that fails verification, is blocked, or already has a decision | Approving something other than what was produced | `run.record_review` | `test_human_review_is_recorded_once_and_only_on_an_intact_run` |
| A-06 | Metered calls: every model call is an audit event with agent, model, tokens, cost and whether the reply was accepted | Cost figures that cannot be traced to calls | `context.Context._meter` | `test_every_model_call_is_metered_and_costed_by_agent` |
| A-07 | Rule files on record: the spec and the routing file are copied into the run, and the hashes of the spec, test data, field catalog and routing file are in the first event | Not knowing which rules a run was approved under | `run.run_pipeline` | `test_every_model_call_is_metered_and_costed_by_agent` |

## Known limits

- The hash chain detects changes to part of the trail. Someone who can rewrite the entire
  `audit.jsonl` and every artifact can produce a new consistent run. Signing the head, or
  publishing it somewhere the pipeline cannot write, closes that; it is on the roadmap.
- G-09 is a prompt-level control. It reduces the risk of prompt injection and does not remove it,
  which is why G-04, G-08 and C-05 exist: an agent that is steered by a page still cannot
  leave the system under test, write outside its area, or confirm its own result.
- The LLM agents have only been exercised through scripted stand-ins. See Status in the README.
- Cost figures from offline runs use estimated token counts, and the prices in the bundled routing
  file are illustrative. C-14 and G-14 are proven on those numbers; real spend needs real prices.
- Cleanup finds rows by the run tag, so a declared table must receive a tagged value (an email
  or a text). A table that only receives untagged values is still caught by the baseline row
  count in C-13, which blocks the run, but it cannot be cleaned automatically.
- When the cleanup audit fails, the leftover rows are reported and left in place for a person
  to look at. The pipeline does not guess which rows to delete from a table it was not told about.
- Cleanup supports SQLite only.
- The video shows the reproduction, not the original execution. The original is documented by
  its screenshots and page snapshots; the video is what proves the failure happens again.
- Only failures confirmed by the checker become bug candidates. A disputed result goes to
  "needs human attention" without a video.
- A confirmed candidate produces a ticket file. Nothing is sent to a tracker.
