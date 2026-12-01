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
           "06-automation/round-*/conftest.py", "06-automation/round-*/pytest.ini", "summary.json")),
    Agent("field-scout", "rule", "Compares the inputs of the system under test with the QA's field catalog",
          ("00-intake/field-coverage.json", "00-intake/field-proposals.yaml")),
    Agent("test-designer", "llm", "Writes Gherkin scenarios from the requirements",
          ("01-design/round-*/feature.feature",)),
    Agent("design-gate", "rule", "Lints the Gherkin and checks requirement coverage",
          ("01-design/round-*/review.json",), reviews="test-designer"),
    Agent("manual-executor", "llm", "Executes each scenario by hand in a real browser and collects evidence",
          ("02-manual/*",)),
    Agent("execution-checker", "llm", "Re-judges every expected result from the evidence, blind to the executor's verdict",
          ("03-check/*",), reviews="manual-executor"),
    Agent("test-reporter", "rule", "Computes the test report, defect reports and coverage from checked results",
          ("04-report/*",)),
    Agent("automation-gate", "rule", "Decides, per scenario, whether automation may start",
          ("05-gate/*",)),
    Agent("automation-engineer", "llm", "Writes the automated tests for the approved scenarios",
          ("06-automation/round-*/test_*.py",)),
    Agent("automation-verifier", "rule", "Statically checks the generated tests, then runs them repeatedly",
          ("07-verification/*",), reviews="automation-engineer"),
    Agent("test-data-janitor", "rule", "Deletes the test data the run created in the database",
          ("08-cleanup/cleanup.json",)),
    Agent("cleanup-auditor", "rule", "Checks, read-only, that no test data from the run is left in the database",
          ("08-cleanup/audit.json",), reviews="test-data-janitor"),
    Agent("cost-auditor", "rule", "Reports model usage and cost per agent and recommends routing changes",
          ("09-cost/*",)),
    Agent("pr-builder", "rule", "Assembles the pull request package for human review",
          ("10-pr/*",)),
    Agent("human-reviewer", "human", "Reviews the pull request and records the final decision",
          ("11-review/*",), reviews="pr-builder"),
]

AGENTS: dict[str, Agent] = {agent.id: agent for agent in _AGENTS}
