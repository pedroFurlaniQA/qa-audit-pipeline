"""Run settings. Every loop in the pipeline is bounded by one of these.
Which model each agent uses is not here: that is config/model-routing.yaml."""
import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    max_design_rounds: int = 2
    max_automation_rounds: int = 2
    max_output_attempts: int = 2  # attempts per model call before the stage gives up
    flake_runs: int = 3  # times the generated suite must pass in a row
    max_parallel: int = 3  # scenarios executed at the same time
    call_timeout: float = 60.0
    knowledge_top_k: int = 3  # rule cards retrieved from the knowledge base per task
    headless: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        env = os.environ.get
        return cls(
            max_design_rounds=int(env("MAX_DESIGN_ROUNDS") or cls.max_design_rounds),
            max_automation_rounds=int(env("MAX_AUTOMATION_ROUNDS") or cls.max_automation_rounds),
            max_output_attempts=int(env("MAX_OUTPUT_ATTEMPTS") or cls.max_output_attempts),
            flake_runs=int(env("FLAKE_RUNS") or cls.flake_runs),
            max_parallel=int(env("MAX_PARALLEL") or cls.max_parallel),
            call_timeout=float(env("CALL_TIMEOUT") or cls.call_timeout),
            knowledge_top_k=int(env("KNOWLEDGE_TOP_K") or cls.knowledge_top_k),
            headless=(env("HEADLESS") or "true").lower() != "false",
        )
