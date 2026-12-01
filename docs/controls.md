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
| C-18 | Test design techniques: a declared boundary needs scenarios below, at and above it; a demanded technique needs a tagged scenario | Coverage that touches every criterion and still misses the limit where defects are | `gherkin.lint` (G016, G017), `spec.load_spec` | `test_each_rule_catches_its_violation` (gherkin), `test_test_design_demands_in_the_spec_are_validated` |
| C-19 | Mutation check: with the expected result of its scenario removed from the page, every generated test must fail | Automated tests that are green and check nothing | `stages/verify._mutation_check`, harness `conftest.py` | `test_tests_that_pass_without_the_expected_result_are_rejected_by_mutation`, `test_real_tests_fail_when_the_expected_result_is_removed` |
| C-20 | Measured agents: an evaluation set and a threshold per LLM agent, run through the same path as a run, with an exit code | Changing a skill, a lesson or a model on the strength of one good-looking run | `evalsuite.py`, `evals/*.yaml` | `test_evaluation_sets_measure_every_agent_and_fail_the_one_that_is_wrong`, `test_an_evaluation_can_trial_an_agent_on_another_tier` |
| C-21 | Approved lessons: a rejected bug candidate proposes a lesson; it reaches an agent only after a named person approves it, and only the agent it names | The same design mistake repeated run after run, or agents rewriting their own instructions | `run.approve_lesson`, `skills.load_skills` | `test_a_rejected_candidate_needs_a_reason_and_creates_no_ticket` |
| C-22 | Test levels: a requirement declares the levels it is verified at, a scenario has one level and uses only its sentences, and every declared level has a scenario | A business rule checked only through the screens, or a "API test" that quietly drives a browser | `gherkin.lint` (G018, G019), `spec.load_spec` | `test_each_rule_catches_its_violation` (gherkin), `test_test_design_demands_in_the_spec_are_validated` |
| C-23 | Depth follows risk: a high-risk requirement needs a scenario tagged with a technique besides its happy path | The most important behaviour getting the thinnest testing | `gherkin.lint` (G021) | `test_each_rule_catches_its_violation` (gherkin) |
| C-24 | Clean code review: generated tests are short, linear, free of leftovers, unused code and duplication, and locate elements as a user does; checked on the code before anything runs | A suite that passes today and nobody can maintain tomorrow | `stages/verify._clean_code` (C001 to C006) | `test_each_rule_catches_its_violation` (verifier), `test_a_test_too_long_to_read_at_once_is_rejected`, `test_generated_tests_that_break_the_clean_code_rules_are_sent_back_before_running` |
| C-25 | Standards with a source: every rule card cites a registered document and section, and may only claim enforcement by a gate rule that exists | Rules of unknown origin, or documentation that says a control exists when it does not | `knowledge.load_knowledge`, `rules.py` | `test_bundled_cards_cite_a_source_and_only_real_gate_rules`, `test_a_card_without_a_real_source_or_a_real_rule_is_rejected` |
| C-26 | Measured retrieval: tasks with known cards and a recall threshold, with an exit code | Agents quietly receiving the wrong rule, or none | `knowledge.evaluate`, `evals/knowledge.yaml` | `test_retrieval_quality_is_measured_and_meets_its_threshold` |
| C-27 | Reproduction below the UI: a failed API or integration scenario is repeated from scratch with new data and judged by the independent checker; the package carries the exchange | A service defect reported on one execution, or waved away for lack of a video | `stages/bugs.reproduce_service` | `test_a_failure_below_the_ui_is_packaged_with_the_exchange_instead_of_a_video` |
| C-28 | Human decision on everything learned: examples, pitfalls and feedback enter the knowledge base only when a named person approves the proposal; a rejection needs a reason | Agents rewriting their own instructions; a wrong lesson spreading to every later run | `learning.decide`, `knowledge.load_knowledge` (requires `approved_by`) | `test_a_mistake_caught_by_the_gate_becomes_a_pitfall_the_designer_is_told_about_next_time`, `test_nothing_unapproved_or_malformed_enters_the_knowledge_base`, `test_an_approval_that_breaks_the_knowledge_base_is_refused_and_changes_nothing` |
| C-29 | Regression check on every approval: the change is applied to a copy, which must load and keep its retrieval evaluation above the threshold | An improvement that quietly makes the agents receive the wrong rules | `learning._checked_copy`, `knowledge.evaluate` | `test_an_approval_that_breaks_the_knowledge_base_is_refused_and_changes_nothing` |
| C-30 | Examples only from signed-off work: a scenario becomes an example proposal only if it passed, was confirmed, automated and verified, and a person approved the pull request | Keeping a wrong scenario as the pattern to follow | `learning.collect` | `test_a_mistake_only_a_person_saw_becomes_a_guardrail_and_approved_scenarios_become_examples` |
| C-31 | Tested guardrails: a guardrail must catch the mistake it comes from and must not reject any approved example or known-good scenario set | A new rule that does nothing, or one that blocks correct work | `learning.add_guardrail`, `gherkin.guardrail_findings` | `test_a_mistake_only_a_person_saw_becomes_a_guardrail_and_approved_scenarios_become_examples`, `test_a_guardrail_of_the_qa_is_a_rule_of_the_design_gate` |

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
| G-09 | Untrusted page content: a skill shared by the executor, the checker and the bug analyst marks page text, evidence and screenshots as data, not instructions | Prompt injection from the system under test | `skills/untrusted-content/SKILL.md`, `skills/manifest.yaml` | `test_bundled_skills_load_and_every_llm_agent_gets_instructions` (the skill is loaded); the `instruction-in-the-page` evaluation case measures whether a model obeys it |
| G-10 | Fixed harness: `conftest.py` and `pytest.ini` are written by the pipeline, with strict markers | Generated tests weakening their own environment | `stages/automation.py`, `agents.py` | `test_an_agent_cannot_write_outside_its_area` |
| G-11 | Generated data only: values for catalogued fields come from the fake field generator; a hand-written value or an unknown placeholder is rejected | Real or model-invented personal data in scenarios, evidence and test code | `fakedata.py`, `gherkin.lint` (G010, G012) | `test_each_rule_catches_its_violation` (gherkin), `test_generated_values_follow_the_catalog_rules_and_carry_the_run_tag` |
| G-12 | Satisfiable catalog: every field rule is exercised when the catalog is loaded | A run failing halfway on an impossible rule | `fakedata.load_catalog` | `test_an_inconsistent_catalog_is_rejected_when_it_is_loaded` |
| G-13 | Explicit routing: every LLM agent has a tier and a written reason; an incomplete routing file stops the run before it starts | An agent silently running on a default, usually the most expensive, model | `routing.load_routing`, `context.Context.ask` | `test_an_incomplete_routing_file_is_rejected`, `test_every_model_call_is_metered_and_costed_by_agent` |
| G-14 | Run budget: the cost so far is checked before every model call; at the budget further calls are refused and the run ends `BLOCKED` | A loop or a large spec spending without limit | `context.Context.ask`, `stages/cost.py` | `test_run_blocks_when_the_budget_is_spent` |
| G-15 | Scoped deletion: the janitor deletes only rows carrying this run's tag, only in declared tables, with table and column names validated | Cleanup deleting pre-existing data, another run's data, or running injected SQL | `database.delete_tagged` | `test_cleanup_deletes_only_this_runs_rows_in_the_declared_tables`, `test_cleanup_rules_cannot_carry_sql` |
| G-16 | Third-person scenarios: a step containing "I", "my", "me", "we" or "our" outside a quoted value is rejected | Scenarios written as a tester's actions instead of the user's behaviour | `gherkin.lint` (G013) | `test_each_rule_catches_its_violation` (gherkin), `test_first_person_words_inside_a_quoted_value_are_allowed` |
| G-17 | Facts before the model's view: the bug report is computed from the execution and the evidence; the analyst's assessment is a separate, labelled section, validated against a schema, and optional | A model's guess being read as a finding, or a missing assessment blocking triage | `stages/bugs.py` (`_report`, `_parse`, `analyse`) | `test_a_failed_scenario_is_packaged_for_triage_with_video_report_and_scenario`, `test_the_triage_package_survives_an_analyst_that_gives_no_valid_answer` |
| G-18 | Instructions are files: an agent's prompt is its skills from `skills/`, nothing in code; a missing, unused or malformed skill stops the run before it starts | Hidden or drifting prompts; an agent running without part of its instructions | `skills.load_skills`, `context.Context.ask` | `test_a_broken_skill_set_is_rejected_before_a_run_starts`, `test_bundled_skills_load_and_every_llm_agent_gets_instructions` |
| G-19 | One step vocabulary: the agents' text, the design gate and the stand-in are generated from one file; a step outside it is rejected | Designer, executor and engineer disagreeing on what a step means | `skills.load_vocabulary`, `gherkin.lint` (G014) | `test_the_vocabulary_reads_steps_and_rejects_everything_else`, `test_each_rule_catches_its_violation` (gherkin) |
| G-20 | Real elements only: steps may name only pages, fields, buttons and links found in the UI inventory | Scenarios built on guessed names, failing three stages later | `stages/intake.py`, `gherkin.lint` (G015) | `test_steps_may_only_name_elements_that_exist_in_the_ui`, `test_a_scenario_that_names_an_element_the_ui_does_not_have_is_rejected` |
| G-21 | No guessing in the browser: when the element a step names is not on the page, the executor answers "cannot" and the scenario is blocked | A wrong click producing a misleading result | `stages/manual._parser`, `skills/manual-execution` | covered by the `element-is-not-on-the-page` evaluation case |
| G-22 | Screenshots only where they can be read: images go to a model only when its tier is declared `vision: true`, and each call records how many were sent | Paying for images a model ignores, or sending them to one that fails on them | `context.Context.ask`, `routing.Tier` | `test_images_are_sent_only_to_a_tier_declared_as_able_to_see`, `test_the_checker_gets_the_screenshot_and_the_executor_does_not` |
| G-23 | Secrets out of test reports: pytest runs with short tracebacks and its report is redacted before it is recorded | A failing generated test printing fixture values, including the test password, into the run | `stages/verify._run_suite` | `test_the_secret_never_reaches_a_prompt_or_the_run_directory` |
| G-24 | Real endpoints and tables only: a service step may call only what the API contract declares and name only tables and columns the database has | Scenarios built on a guessed API or schema | `gherkin.lint` (G020), `stages/intake.py`, `stages/service.py` | `test_each_rule_catches_its_violation` (gherkin), `test_database_steps_may_only_name_tables_and_columns_that_exist`, `test_a_scenario_that_mixes_levels_or_calls_an_undeclared_endpoint_never_reaches_execution` |
| G-25 | No model where none is needed: API and integration steps are executed by code, and every expected result is still re-judged blind by the checker from the recorded exchange | A model improvising a request; paying tokens for a mechanical step; an executor marking its own work | `stages/service.py`, `stages/check.py` | `test_api_and_integration_scenarios_are_executed_by_code_and_still_checked_blind` |
| G-26 | Read-only view of the backend: tests and executors can count rows and nothing else; tests may not import a database or HTTP library | A test "fixing" the data it is supposed to verify | harness `conftest.py` (`Database`), `database.count_where`, static review A002 | `test_an_api_test_asserts_with_plain_asserts_and_needs_no_browser` |
| G-27 | Mutation below the UI: the response and the row count are withheld, and every API and integration test must fail | Service tests that assert nothing about the answer | harness `conftest.py` (`ApiClient`, `Database`), `stages/verify.mutation_targets` | `test_real_tests_fail_when_the_expected_result_is_removed`, `test_tests_that_pass_without_the_expected_result_are_rejected_by_mutation` |
| G-28 | Cards by addressee: an agent receives only the cards written for it, a card that matches nothing is not sent, and the agents called once per step receive none | An agent applying a rule meant for another job; prompt cost multiplied by every step | `knowledge.KnowledgeBase.retrieve`, `context.Context.standards` | `test_retrieval_gives_each_agent_the_cards_that_fit_its_task`, `test_the_agents_are_given_the_standards_that_fit_their_task_and_the_run_records_which` |
| G-29 | Invalid values only on purpose: a request field mapped to a generated field takes its placeholder; only a @negative scenario may send a hand-written value | Hand-made personal data entering through the API instead of the screen | `gherkin.lint` (G012) | `test_only_a_negative_scenario_may_send_an_invalid_value_to_a_generated_field` |
| G-30 | Learning from intact runs only: a run that fails the integrity check produces no proposals | Teaching the agents from a report that was edited | `learning.collect`, `audit.verify_run` | `test_a_mistake_only_a_person_saw_becomes_a_guardrail_and_approved_scenarios_become_examples` |
| G-31 | Bounded feedback: the outcome of earlier runs moves an item by at most 20%, and only from counts a person approved | One bad run burying a correct rule; a self-reinforcing ranking nobody looked at | `knowledge.KnowledgeBase.boost` | `test_feedback_from_earlier_runs_moves_an_item_up_or_down_within_bounds` |
| G-32 | Learned items by addressee and by similarity: examples and pitfalls go to the designer only, and only for a requirement they match | A pattern from one feature copied into an unrelated one | `knowledge.KnowledgeBase.retrieve` | `test_approved_examples_and_pitfalls_are_given_to_the_designer_for_a_similar_requirement` |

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
| A-08 | Skills on record: the version and hash of every skill, the skills each agent loaded and the hash of the lessons file are in the first event | Not knowing what the agents were told in a given run | `skills.SkillSet.record`, `run.run_pipeline` | `test_the_run_records_the_skills_and_the_ui_inventory_it_used` |
| A-09 | Standards on record: the hash of the knowledge base, the number of unsigned cards, the base as used, and every retrieval with its cards and scores | Not knowing which rules an agent was given, or that they were never reviewed | `knowledge.KnowledgeBase.record`, `run.run_pipeline`, `context.Context.standards`, `stages/pr.py` | `test_the_agents_are_given_the_standards_that_fit_their_task_and_the_run_records_which` |
| A-10 | Ledger of decisions: every approval, rejection and guardrail is appended with who, when, the item and the check it passed, each entry chained to the one before | Not knowing who taught the agents what, or a decision removed afterwards | `learning._record`, `learning.verify_ledger` | `test_a_mistake_only_a_person_saw_becomes_a_guardrail_and_approved_scenarios_become_examples` |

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
- The UI inventory holds what each page shows on load. An element that appears only after an
  action is not in it, so a correct step naming it would be rejected by G015; add that state
  as a page of its own.
- The mutation check removes expected texts. Tests whose scenario only asserts a URL or an
  absence are reported as not mutated.
- G-23 was found by C-19: the first mutation run made a generated test fail for the first
  time, and pytest printed the fixtures, password included, into its report. The test for
  G-07 caught it.
- The rule cards paraphrase the standards and nobody has signed them. Section numbers and titles
  of the ISTQB syllabi were compared with the published PDFs and the ISO clause titles with the
  publisher's previews; the body of the ISO standards was not read. C-25 proves a card has a
  source, not that the card is right.
- Retrieval is lexical. A task worded with a synonym that is not in a card's keywords does not
  find the card. C-26 was measured on tasks written together with the cards.
- Whether a model applies a card it was given is not verified. The cards that matter are the
  ones linked to a gate rule; the others are guidance.
- Below the UI the executors speak JSON over HTTP without authentication, integration means
  API plus database, and the database is SQLite. C-27 has no video because there is no screen.
- C006 rejects every `page.locator` call, including a legitimate one by test id. That is a
  deliberate, strict default; relax it in `stages/verify.py` if your product uses test ids.
- The learning loop proposes with rules, not with a model: it records what happened, and the QA
  supplies the wording and the judgement. A guardrail is a pattern over step text.
- The built-in embedder matches forms of a word, not meanings. The provider embedder was not run.
- Whether examples and pitfalls improve a model's scenarios is not measured: the stand-in does
  not read them. C-28 to C-31 prove the loop, not its effect.
- The evaluation sets are small and were written with the bundled product. They show the
  mechanism; their scores say nothing about a real model until it is run on them.
