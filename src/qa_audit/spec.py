"""The input of a run: requirements with acceptance criteria, the system under test, test data."""
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from .fakedata import Catalog, load_catalog

PLACEHOLDER = re.compile(r"\{\{([\w.]+)\}\}")
FAKE = "fake."  # {{fake.<field>}} is generated; any other {{name}} comes from the test data file
RISKS = ("high", "medium", "low")
TECHNIQUES = ("boundary", "negative", "equivalence")  # test design techniques a requirement can demand
LEVELS = ("ui", "api", "integration")  # test levels a requirement can be verified at
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


class SpecError(ValueError):
    pass


@dataclass(frozen=True)
class Spec:
    path: Path
    feature: str
    site: Path
    server: Path | None  # module with serve(site, db_path); None serves the site statically
    pages: dict[str, str]
    requirements: tuple[dict, ...]
    testdata_path: Path
    testdata: dict[str, str]
    secrets: tuple[str, ...]  # names of the test-data entries that are secret
    catalog: Catalog  # generated fields
    database: Path | None
    cleanup: tuple[dict, ...]  # {table, marker_column}
    endpoints: tuple[dict, ...] = ()  # the API contract: {method, path, fields: {request field: catalog field or None}}

    def endpoint(self, method: str, path: str) -> dict | None:
        return next((e for e in self.endpoints if e["method"] == method and e["path"] == path), None)

    def request_fields(self) -> dict[str, str | None]:
        """Every request field of the API contract -> the catalog field that generates its value, if any."""
        return {name: field for endpoint in self.endpoints for name, field in endpoint["fields"].items()}

    @property
    def criteria(self) -> dict[str, dict]:
        """Acceptance criterion id -> the requirement it belongs to."""
        return {ac["id"]: req for req in self.requirements for ac in req["acceptance_criteria"]}

    def requirement(self, req_id: str) -> dict | None:
        return next((req for req in self.requirements if req["id"] == req_id), None)

    def placeholders(self, text: str) -> list[str]:
        return PLACEHOLDER.findall(text)

    def known(self, placeholder: str) -> bool:
        if placeholder.startswith(FAKE):
            return placeholder[len(FAKE):] in self.catalog.fields
        return placeholder in self.testdata

    def resolve(self, text: str, fake: Mapping[str, str], test_data: bool = True) -> str:
        """Replace placeholders with values. Only the harness calls this, never a model.
        With test_data=False only generated fields are filled in, so secrets stay as placeholders."""
        def value(match: re.Match) -> str:
            name = match.group(1)
            if name.startswith(FAKE) and name[len(FAKE):] in self.catalog.fields:
                return fake[name[len(FAKE):]]
            if test_data and name in self.testdata:
                return self.testdata[name]
            return match.group(0)

        return PLACEHOLDER.sub(value, text)

    def redact(self, text: str) -> str:
        for name in self.secrets:
            value = str(self.testdata[name])
            if value:
                text = text.replace(value, "{{" + name + "}}")
        return text

    def leaked_secrets(self, text: str) -> list[str]:
        return [name for name in self.secrets if str(self.testdata[name]) in text]


def load_spec(path: Path, database: Path | None = None) -> Spec:
    """`database` overrides the path in the spec (used by the tests to work on a throwaway copy)."""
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
    server = (path.parent / sut["server"]).resolve() if sut.get("server") else None
    if server and not server.is_file():
        raise SpecError(f"{path.name}: system_under_test.server {server} does not exist")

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
        unknown = [technique for technique in req.get("techniques", []) if technique not in TECHNIQUES]
        if unknown:
            raise SpecError(f"{path.name}: {req['id']} asks for unknown techniques {unknown}; use {TECHNIQUES}")
        for boundary in req.get("boundaries", []):
            if not all(str(boundary.get(key, "")).strip() for key in ("field", "value", "below", "above")):
                raise SpecError(f"{path.name}: every boundary of {req['id']} needs field, value, below and above")
        if req.get("boundaries") and "boundary" not in req.get("techniques", []):
            raise SpecError(f"{path.name}: {req['id']} declares boundaries, so its techniques must include boundary")
        levels = req.get("levels", ["ui"])
        if not isinstance(levels, list) or not levels or not set(levels) <= set(LEVELS):
            raise SpecError(f"{path.name}: {req['id']} has levels {levels}; use a list of {LEVELS}")

    testdata_path, testdata, secrets = path, {}, ()
    if raw.get("test_data"):
        testdata_path = (path.parent / raw["test_data"]).resolve()
        loaded = yaml.safe_load(testdata_path.read_text(encoding="utf-8")) or {}
        testdata = {str(key): str(value) for key, value in (loaded.get("data") or {}).items()}
        secrets = tuple(loaded.get("secrets") or ())
        unknown = [name for name in secrets if name not in testdata]
        if unknown:
            raise SpecError(f"{testdata_path.name}: secrets {unknown} are not in data")

    catalog = load_catalog((path.parent / raw["fields"]).resolve()) if raw.get("fields") else Catalog(path, {}, ())
    for name, rule in catalog.fields.items():
        if rule["page"] not in pages:
            raise SpecError(f"{catalog.path.name}: {name} is on page {rule['page']!r}, which is not in the spec")

    db_config = sut.get("database") or {}
    cleanup = tuple(db_config.get("cleanup") or ())
    if database is None and db_config.get("path"):
        database = (path.parent / db_config["path"]).resolve()
    if any(not rule.get("table") or not rule.get("marker_column") for rule in cleanup):
        raise SpecError(f"{path.name}: every database.cleanup rule needs a table and a marker_column")
    if cleanup and database is None:
        raise SpecError(f"{path.name}: database.cleanup is set but database.path is not")
    if server and database is None:
        raise SpecError(f"{path.name}: a server needs system_under_test.database.path")
    endpoints = []
    for endpoint in (sut.get("api") or {}).get("endpoints") or []:
        method, route, fields = endpoint.get("method"), str(endpoint.get("path", "")), endpoint.get("fields") or {}
        if method not in METHODS or not route.startswith("/"):
            raise SpecError(f"{path.name}: an API endpoint needs a method of {METHODS} and a path starting with /")
        unknown = [field for field in fields.values() if field is not None and field not in catalog.fields]
        if unknown:
            raise SpecError(f"{path.name}: {method} {route} maps request fields to {unknown}, "
                            f"which are not in {catalog.path.name}")
        endpoints.append({"method": method, "path": route, "fields": dict(fields)})
    wanted = {level for req in requirements for level in req.get("levels", ["ui"])}
    if wanted & {"api", "integration"} and not endpoints:
        raise SpecError(f"{path.name}: a requirement is tested at the api or integration level, "
                        "so system_under_test.api.endpoints must declare the API contract")
    if "integration" in wanted and database is None:
        raise SpecError(f"{path.name}: a requirement is tested at the integration level, "
                        "so system_under_test.database.path is needed")
    return Spec(path, feature, site, server, pages, requirements, testdata_path, testdata, secrets,
                catalog, database, cleanup, tuple(endpoints))
