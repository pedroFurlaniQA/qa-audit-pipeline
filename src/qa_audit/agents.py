"""Who takes part in a run, what each one is responsible for, and where each one may write.

This registry is the source of truth for two controls:
- least privilege: an actor can only write artifacts matching its `writes` patterns
  (enforced by ArtifactStore), so an agent cannot edit another agent's work or evidence;
- separation of duties: work is reviewed by a different actor than the one who produced it
  (`reviews` names whose work an actor checks).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Agent:
    id: str
    kind: str  # "llm" (a model decides), "rule" (deterministic code), "human", "system"
    duty: str
    writes: tuple[str, ...]
    reviews: str | None = None


_AGENTS = [
    Agent("pipeline", "system", "Orchestrates the run and owns the test harness",
          ("00-intake/spec.yaml", "00-intake/model-routing.yaml", "00-intake/db-baseline.json",
           "07-automation/round-*/conftest.py", "07-automation/round-*/pytest.ini", "summary.json")),
    Agent("field-scout", "rule", "Inventories the fields, buttons and links of every page and compares the inputs with the QA's field catalog",
          ("00-intake/field-coverage.json", "00-intake/field-proposals.yaml", "00-intake/ui-inventory.json",
           "00-intake/service-inventory.json")),
    Agent("standards-librarian", "rule", "Retrieves, for each agent's task, the rules of the knowledge base that apply to it",
          ("00-intake/knowledge.json",)),
    Agent("test-designer", "llm", "Writes Gherkin scenarios from the requirements",
          ("01-design/round-*/feature.feature",)),
    Agent("design-gate", "rule", "Lints the Gherkin and checks requirement coverage",
          ("01-design/round-*/review.json",), reviews="test-designer"),
    Agent("manual-executor", "llm", "Executes each UI scenario by hand in a real browser and collects evidence",
          ("02-manual/*",)),
    Agent("api-executor", "rule", "Executes each API scenario over HTTP and records every request and response",
          ("02-manual/*",)),
    Agent("integration-executor", "rule", "Executes each integration scenario: API calls plus read-only checks of the stored data",
          ("02-manual/*",)),
    Agent("execution-checker", "llm", "Re-judges every expected result from the evidence, blind to the executor's verdict",
          ("03-check/*",), reviews="manual-executor"),
    Agent("test-reporter", "rule", "Computes the test report, defect reports and coverage from checked results",
          ("04-report/*",)),
    Agent("bug-reproducer", "rule", "Replays each failed scenario in a clean session on video and packages it for triage",
          ("05-bugs/BUG-???/reproduction.webm", "05-bugs/BUG-???/reproduction.json", "05-bugs/BUG-???/evidence.*",
           "05-bugs/BUG-???/scenario.feature", "05-bugs/BUG-???/candidate.json", "05-bugs/BUG-???/report.md")),
    Agent("bug-analyst", "llm", "Writes an assessment of each bug candidate for the QA to judge",
          ("05-bugs/BUG-???/analysis.json",)),
    Agent("automation-gate", "rule", "Decides, per scenario, whether automation may start",
          ("06-gate/*",)),
    Agent("automation-engineer", "llm", "Writes the automated tests for the approved scenarios",
          ("07-automation/round-*/test_*.py",)),
    Agent("automation-verifier", "rule", "Statically checks the generated tests, then runs them repeatedly",
          ("08-verification/*",), reviews="automation-engineer"),
    Agent("test-data-janitor", "rule", "Deletes the test data the run created in the database",
          ("09-cleanup/cleanup.json",)),
    Agent("cleanup-auditor", "rule", "Checks, read-only, that no test data from the run is left in the database",
          ("09-cleanup/audit.json",), reviews="test-data-janitor"),
    Agent("cost-auditor", "rule", "Reports model usage and cost per agent and recommends routing changes",
          ("10-cost/*",)),
    Agent("pr-builder", "rule", "Assembles the pull request package for human review",
          ("11-pr/*",)),
    Agent("qa-triage", "human", "Decides whether each bug candidate is a real bug",
          ("12-triage/BUG-???.json",), reviews="bug-analyst"),
    Agent("ticket-writer", "rule", "Writes the ticket for a bug candidate the QA confirmed",
          ("12-triage/BUG-???-ticket.md",)),
    Agent("lesson-writer", "rule", "Proposes a lesson for the agents when the QA rejects a bug candidate as a test or requirement problem",
          ("12-triage/BUG-???-lesson.yaml",)),
    Agent("human-reviewer", "human", "Reviews the pull request and records the final decision",
          ("13-review/*",), reviews="pr-builder"),
]

AGENTS: dict[str, Agent] = {agent.id: agent for agent in _AGENTS}
