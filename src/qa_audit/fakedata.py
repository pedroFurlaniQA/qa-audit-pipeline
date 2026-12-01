"""Fake field generator: invents the values typed into the system under test.

Values come from the rules in the field catalog (specs/<feature>.fields.yaml), never from a
database and never from a model. That keeps real customer data out of prompts, evidence and
test code, makes every value reproducible from (tag, salt), and marks generated records with
the run tag so they can be found and deleted afterwards.

Try it:  python -m qa_audit.fakedata specs/tessera-store.fields.yaml --tag qademo
"""
import argparse
import random
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

FIRST_NAMES = ["Marina", "Rafael", "Beatriz", "Thiago", "Camila", "Diego", "Larissa", "Bruno", "Aline", "Felipe"]
LAST_NAMES = ["Costa", "Almeida", "Ribeiro", "Carvalho", "Barros", "Teixeira", "Moraes", "Pires", "Rezende", "Farias"]
WORDS = ["amber", "birch", "cobalt", "delta", "ember", "fjord", "garnet", "harbor", "indigo", "juniper"]


class CatalogError(ValueError):
    pass


def _number(rng: random.Random, tag: str, rule: dict) -> str:
    return str(rng.randint(int(rule.get("min", 0)), int(rule.get("max", 999))))


# generator name -> function(rng, run tag, field rule) -> value
GENERATORS = {
    "first_name": lambda rng, tag, rule: rng.choice(FIRST_NAMES),
    "last_name": lambda rng, tag, rule: rng.choice(LAST_NAMES),
    "full_name": lambda rng, tag, rule: f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
    # example.test is reserved for testing and can never be a real mailbox
    "email": lambda rng, tag, rule: f"{tag}.{rng.randrange(16 ** 6):06x}@example.test",
    "phone": lambda rng, tag, rule: f"+55 {rng.randint(11, 99)} 9{rng.randint(0, 9999):04d}-{rng.randint(0, 9999):04d}",
    "text": lambda rng, tag, rule: f"{tag} {rng.choice(WORDS)} {rng.choice(WORDS)}",
    "number": _number,
    "choice": lambda rng, tag, rule: str(rng.choice(rule["choices"])),
}
TRUNCATABLE = ("first_name", "last_name", "full_name", "text")


@dataclass(frozen=True)
class Catalog:
    path: Path
    fields: dict[str, dict]  # name -> {page, label, generator, ...}
    not_generated: tuple[dict, ...]  # {page, label, reason}

    def field_for(self, page: str, label: str) -> str | None:
        return next((name for name, rule in self.fields.items()
                     if rule["page"] == page and rule["label"].lower() == label.lower()), None)

    def by_label(self) -> dict[str, list[str]]:
        """Lower-cased UI label -> the catalog fields with that label (on any page)."""
        labels: dict[str, list[str]] = {}
        for name, rule in self.fields.items():
            labels.setdefault(rule["label"].lower(), []).append(name)
        return labels


class FieldGenerator:
    """fake["customer_email"] -> a value for that field. The same name gives the same value
    within one generator, so a scenario can type a value and later expect to see it."""

    def __init__(self, catalog: Catalog, tag: str, salt: str = ""):
        self.catalog = catalog
        self.tag = tag
        self._random = random.Random(f"{tag}:{salt}")
        self._values: dict[str, str] = {}

    def __getitem__(self, name: str) -> str:
        if name not in self._values:
            rule = self.catalog.fields.get(name)
            if rule is None:
                raise KeyError(f"{name!r} is not in the field catalog {self.catalog.path.name}")
            value = GENERATORS[rule["generator"]](self._random, self.tag, rule)
            limit = rule.get("max_length")
            if limit and len(value) > limit:
                if rule["generator"] not in TRUNCATABLE:
                    raise CatalogError(f"{name}: a generated {rule['generator']} does not fit max_length {limit}")
                value = value[:limit].rstrip()
            if rule.get("pattern") and not re.fullmatch(rule["pattern"], value):
                raise CatalogError(f"{name}: generated value {value!r} does not match pattern {rule['pattern']}")
            self._values[name] = value
        return self._values[name]

    def all(self) -> dict[str, str]:
        return {name: self[name] for name in self.catalog.fields}


def load_catalog(path: Path) -> Catalog:
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    fields = raw.get("fields") or {}
    for name, rule in fields.items():
        if not re.fullmatch(r"\w+", str(name)):
            raise CatalogError(f"{path.name}: field name {name!r} must be letters, digits and underscores")
        if not isinstance(rule, dict) or not rule.get("page") or not rule.get("label"):
            raise CatalogError(f"{path.name}: {name} needs a page and a label")
        if rule.get("generator") not in GENERATORS:
            raise CatalogError(f"{path.name}: {name} needs a generator, one of {sorted(GENERATORS)}")
        if rule["generator"] == "choice" and not rule.get("choices"):
            raise CatalogError(f"{path.name}: {name} uses the choice generator and needs choices")
    not_generated = tuple(raw.get("not_generated") or ())
    for entry in not_generated:
        if not entry.get("page") or not entry.get("label") or not entry.get("reason"):
            raise CatalogError(f"{path.name}: every not_generated entry needs a page, a label and a reason")
    catalog = Catalog(path, fields, not_generated)
    for attempt in range(20):  # the rules must be satisfiable, whatever the seed
        FieldGenerator(catalog, "qacheck", str(attempt)).all()
    return catalog


def main() -> None:
    parser = argparse.ArgumentParser(description="Print generated values for every field in a catalog.")
    parser.add_argument("catalog")
    parser.add_argument("--tag", default="qademo", help="run tag embedded in generated values")
    parser.add_argument("--salt", default="1", help="change it to get a different set of values")
    args = parser.parse_args()
    catalog = load_catalog(Path(args.catalog))
    for name, value in FieldGenerator(catalog, args.tag, args.salt).all().items():
        rule = catalog.fields[name]
        print(f'{name:<20} {value:<40} {rule["page"]} / "{rule["label"]}"')


if __name__ == "__main__":
    main()
