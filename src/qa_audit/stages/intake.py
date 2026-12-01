"""Stage 0: the field scout compares the inputs of the system under test with the field catalog.

The catalog is a rule file and belongs to the QA engineer, so the scout never edits it. When it
finds an input the catalog does not mention, it writes a proposed entry for the QA to review
and the gap is listed in the pull request. A catalog that is out of date is visible, not silent.
"""
import re

import yaml

from ..browser import Browser, elements
from ..context import Context, StageBlocked
from ..database import schema

ACTOR = "field-scout"
IGNORED_KINDS = ("input:submit", "input:button", "input:reset", "input:checkbox", "input:radio", "input:file")


def _propose(page: str, label: str, kind: str) -> tuple[str, dict]:
    """A catalog entry for an uncatalogued input, guessed from its type and label."""
    text = label.lower()
    if kind == "input:password":
        return "", {}  # secrets belong in the test data file, never in generated data
    if kind == "input:email" or "mail" in text:
        generator = "email"
    elif kind == "input:tel" or "phone" in text:
        generator = "phone"
    elif kind == "input:number":
        generator = "number"
    elif "name" in text:
        generator = "full_name"
    else:
        generator = "text"
    name = re.sub(r"[^a-z0-9]+", "_", f"{page} {label}".lower()).strip("_")
    return name, {"page": page, "label": label, "generator": generator}


def make_field_scout(ctx: Context):
    def field_scout(state: dict) -> dict:
        catalog = ctx.spec.catalog
        declared = {(entry["page"], entry["label"].lower()) for entry in catalog.not_generated}
        covered, not_generated, gaps, seen = [], [], [], set()
        inventory: dict[str, list[dict]] = {}  # every field, button and link of every page, as the UI names them
        try:
            with Browser(("127.0.0.1", "localhost"), headless=ctx.settings.headless) as browser:
                for page, path in ctx.spec.pages.items():
                    browser.goto(ctx.base_url + path)
                    inventory[page] = list(elements(browser.observe()).values())
                    for element in inventory[page]:
                        kind, label = element["kind"], element["name"]
                        is_input = kind.startswith("input:") or kind in ("textarea", "select")
                        if not is_input or kind in IGNORED_KINDS:
                            continue
                        seen.add((page, label.lower()))
                        entry = {"page": page, "label": label, "kind": kind}
                        field = catalog.field_for(page, label)
                        if field:
                            covered.append(entry | {"field": field})
                        elif (page, label.lower()) in declared:
                            not_generated.append(entry)
                        else:
                            gaps.append(entry)
        except Exception as exc:
            raise StageBlocked(ACTOR, f"could not inspect the system under test: {str(exc).splitlines()[0][:200]}") from exc
        stale = sorted(name for name, rule in catalog.fields.items()
                       if (rule["page"], rule["label"].lower()) not in seen)
        ctx.store.write_json(ACTOR, "00-intake/field-coverage.json",
                             {"catalog": catalog.path.name, "covered": covered, "not_generated": not_generated,
                              "gaps": gaps, "stale_catalog_entries": stale})
        if gaps:
            proposals = dict(_propose(gap["page"], gap["label"], gap["kind"]) for gap in gaps)
            proposals.pop("", None)
            header = ("# Proposed by field-scout. Review, adjust and copy into the field catalog,\n"
                      "# or list the input under not_generated with a reason. Agents cannot edit the catalog.\n")
            ctx.store.write(ACTOR, "00-intake/field-proposals.yaml",
                            header + yaml.safe_dump({"fields": proposals}, sort_keys=False))
        ctx.store.write_json(ACTOR, "00-intake/ui-inventory.json", inventory)
        # What a scenario below the UI may name: the API contract the QA declared and the tables that really exist.
        tables = schema(ctx.spec.database) if ctx.spec.database is not None else None
        ctx.store.write_json(ACTOR, "00-intake/service-inventory.json",
                             {"endpoints": list(ctx.spec.endpoints), "tables": tables or {}})
        ctx.audit.record(ACTOR, "fields.checked", covered=len(covered), not_generated=len(not_generated),
                         gaps=[f'{gap["page"]}/{gap["label"]}' for gap in gaps], stale=stale)
        return {"field_gaps": gaps, "stale_fields": stale, "ui_inventory": inventory, "db_schema": tables}

    return field_scout
