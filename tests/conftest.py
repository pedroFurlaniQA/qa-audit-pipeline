import shutil
from pathlib import Path

import pytest
import yaml

from qa_audit.config import Settings
from qa_audit.knowledge import DEFAULT_KNOWLEDGE_DIR
from qa_audit.offline import OfflineLLM
from qa_audit.run import run_pipeline
from qa_audit.skills import load_skills
from qa_audit.spec import load_spec

ROOT = Path(__file__).parent.parent
SPEC = ROOT / "specs" / "tessera-store.yaml"
ROUTING = ROOT / "config" / "model-routing.yaml"
FEATURE = (ROOT / "specs" / "tessera-store.offline.feature").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def spec():
    return load_spec(SPEC)


@pytest.fixture(scope="session")
def skills():
    return load_skills()


@pytest.fixture(scope="session")
def offline_run(tmp_path_factory):
    """Run the whole pipeline offline (real browser, real database, real pytest) on a throwaway database.
    Returns (run_dir, summary, events, database path)."""
    def run(*inject: str, chat=None, spec=SPEC, routing=ROUTING, knowledge=DEFAULT_KNOWLEDGE_DIR, **settings):
        events: list[dict] = []
        database = tmp_path_factory.mktemp("db") / "store.db"
        run_dir, summary = run_pipeline(spec, tmp_path_factory.mktemp("runs"), chat or OfflineLLM(FEATURE, inject),
                                        Settings(**settings), routing, on_event=events.append, mode="offline",
                                        database=database, knowledge_dir=knowledge)
        return run_dir, summary, events, database

    return run


@pytest.fixture
def variant(tmp_path):
    """A copy of the bundled setup with one file edited, to show what a gap in the QA's setup causes."""
    def make(spec_edit=None, fields_edit=None, routing_edit=None) -> tuple[Path, Path]:
        for name in ("tessera-store.testdata.yaml", "tessera-store.fields.yaml"):
            shutil.copy(SPEC.parent / name, tmp_path / name)
        spec = yaml.safe_load(SPEC.read_text(encoding="utf-8"))
        spec["system_under_test"]["site"] = str(ROOT / "sut" / "site")
        spec["system_under_test"]["server"] = str(ROOT / "sut" / "server.py")
        if spec_edit:
            spec_edit(spec)
        (tmp_path / "spec.yaml").write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
        for name, edit in (("tessera-store.fields.yaml", fields_edit), ("routing.yaml", routing_edit)):
            source = ROUTING if name == "routing.yaml" else tmp_path / name
            data = yaml.safe_load(source.read_text(encoding="utf-8"))
            if edit:
                edit(data)
            (tmp_path / name).write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return tmp_path / "spec.yaml", tmp_path / "routing.yaml"

    return make
