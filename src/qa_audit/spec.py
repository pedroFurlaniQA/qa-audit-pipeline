"""The input of a run: requirements with acceptance criteria, the system under test, test data."""
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
RISKS = ("high", "medium", "low")


class SpecError(ValueError):
    pass


@dataclass(frozen=True)
class Spec:
    path: Path
    feature: str
    site: Path
    pages: dict[str, str]
    requirements: tuple[dict, ...]
    testdata_path: Path
    testdata: dict[str, str]
    secrets: tuple[str, ...]  # names of the test-data entries that are secret

    @property
    def criteria(self) -> dict[str, dict]:
        """Acceptance criterion id -> the requirement it belongs to."""
        return {ac["id"]: req for req in self.requirements for ac in req["acceptance_criteria"]}

    def requirement(self, req_id: str) -> dict | None:
        return next((req for req in self.requirements if req["id"] == req_id), None)

    def placeholders(self, text: str) -> list[str]:
        return PLACEHOLDER.findall(text)

    def resolve(self, text: str) -> str:
        """Replace {{name}} with the test-data value. Only the harness calls this, never a model."""
        return PLACEHOLDER.sub(lambda m: str(self.testdata.get(m.group(1), m.group(0))), text)

    def redact(self, text: str) -> str:
        for name in self.secrets:
            value = str(self.testdata[name])
            if value:
                text = text.replace(value, "{{" + name + "}}")
        return text

    def leaked_secrets(self, text: str) -> list[str]:
        return [name for name in self.secrets if str(self.testdata[name]) in text]


def load_spec(path: Path) -> Spec:
    path = Path(path).resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        sut = raw["system_under_test"]
        site = (path.parent / sut["site"]).resolve()
        pages = dict(sut["pages"])
        requirements = tuple(raw["requirements"])
        feature = str(raw["feature"])
    except (KeyError, TypeError) as exc:
        raise SpecError(f"{path.name}: missing or malformed field {exc}") from exc
    if not site.is_dir():
        raise SpecError(f"{path.name}: system_under_test.site {site} is not a directory")
    if not pages:
        raise SpecError(f"{path.name}: system_under_test.pages is empty")

    seen: set[str] = set()
    for req in requirements:
        criteria = req.get("acceptance_criteria") or []
        if not req.get("id") or not req.get("title") or not criteria:
            raise SpecError(f"{path.name}: every requirement needs an id, a title and acceptance criteria")
        if req.get("risk") not in RISKS:
            raise SpecError(f"{path.name}: {req['id']} needs a risk of {', '.join(RISKS)}")
        for item in [req, *criteria]:
            if not item.get("id") or item["id"] in seen:
                raise SpecError(f"{path.name}: missing or duplicate id {item.get('id')!r}")
            seen.add(item["id"])
        if any(not ac.get("text") for ac in criteria):
            raise SpecError(f"{path.name}: every acceptance criterion of {req['id']} needs a text")

    testdata_path, testdata, secrets = path, {}, ()
    if raw.get("test_data"):
        testdata_path = (path.parent / raw["test_data"]).resolve()
        loaded = yaml.safe_load(testdata_path.read_text(encoding="utf-8")) or {}
        testdata = {str(key): str(value) for key, value in (loaded.get("data") or {}).items()}
        secrets = tuple(loaded.get("secrets") or ())
        unknown = [name for name in secrets if name not in testdata]
        if unknown:
            raise SpecError(f"{testdata_path.name}: secrets {unknown} are not in data")
    return Spec(path, feature, site, pages, requirements, testdata_path, testdata, secrets)
