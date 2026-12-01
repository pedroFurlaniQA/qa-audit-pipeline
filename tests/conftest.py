from pathlib import Path

import pytest

from qa_audit.config import Settings
from qa_audit.offline import OfflineLLM
from qa_audit.run import run_pipeline
from qa_audit.spec import load_spec

ROOT = Path(__file__).parent.parent
SPEC = ROOT / "specs" / "tessera-store.yaml"
FEATURE = (ROOT / "specs" / "tessera-store.offline.feature").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def spec():
    return load_spec(SPEC)


@pytest.fixture(scope="session")
def offline_run(tmp_path_factory):
    """Run the whole pipeline offline (real browser, real pytest) and return (run_dir, summary, events)."""
    def run(*inject: str, chat=None, **settings):
        events: list[dict] = []
        run_dir, summary = run_pipeline(SPEC, tmp_path_factory.mktemp("runs"), chat or OfflineLLM(FEATURE, inject),
                                        Settings(**settings), on_event=events.append, mode="offline")
        return run_dir, summary, events

    return run
