"""The learning loop: what a run got right is kept as a pattern, what it got wrong becomes a
rule, and nothing changes until a QA engineer has looked at it.

    run  ->  collect  ->  proposals  ->  the QA approves, edits or rejects  ->  knowledge base
                                              |                                      |
                                              +---- regression check ----------------+
                                                                                     v
                                                            the next run retrieves what was learned

What a run can teach, and where each lesson comes from:

- example   a scenario that passed, was confirmed, automated, verified, and whose pull request a
            person approved. It is kept as the pattern for similar requirements.
- pitfall   a mistake: a finding of the design gate, a bug candidate the QA rejected as a test
            error or an unclear requirement, or a pull request sent back with a comment.
- feedback  whether the items given to the designer helped: the design passed at the first
            attempt, or a rule one of them enforces was broken anyway. It moves items up or down
            in later retrievals.
- guardrail a check for the design gate, written by the QA from a pitfall the gate did not catch.

No agent writes to the knowledge base. `collect` writes proposals; a named person decides each
one; an approval takes effect only if the knowledge base still loads and its retrieval
evaluation still passes; a guardrail must catch the mistake it comes from and must not reject
any scenario that was already approved. Every decision goes into a hash-chained ledger.
"""
import hashlib
import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import yaml

from .agents import AGENTS
from .audit import AUDIT_FILE, verify_run
from .gherkin import KEYWORDS, GherkinError, Scenario, guardrail_findings, parse
from .knowledge import (
    DEFAULT_KNOWLEDGE_DIR,
    KnowledgeError,
    evaluate,
    load_knowledge,
    parse_guardrail,
    tokens,
)
from .rules import DESIGN_RULES
from .spec import TECHNIQUES

PROPOSALS, LEDGER = "proposals", "ledger.jsonl"
DEFAULT_EVALS = Path(__file__).resolve().parents[2] / "evals" / "knowledge.yaml"
PITFALL_REASONS = ("test-error", "requirement-unclear")
FILES = {"example": ("examples.yaml", "examples", "EX"), "pitfall": ("pitfalls.yaml", "pitfalls", "PF")}


class LearningRefused(Exception):
    pass


# ---------------- small helpers ----------------

def _yaml(path: Path) -> dict:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: dict) -> None:
    """Rewrite a QA-owned YAML file, keeping the comments at its top."""
    header = ""
    if path.exists():
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        header = "".join(lines[:next((i for i, line in enumerate(lines) if not line.startswith("#")), len(lines))])
    path.write_text(header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8",
                    newline="\n")


def _named_human(qa: str) -> str:
    qa = qa.strip()
    if not qa or qa.lower() in AGENTS:
        raise LearningRefused("the decision must be made by a named human, not an agent")
    return qa


def _proposal_id(kind: str, *parts: str) -> str:
    return "P-" + hashlib.sha256("\x1f".join([kind, *parts]).encode("utf-8")).hexdigest()[:8]


def _ledger(directory: Path) -> list[dict]:
    path = Path(directory) / LEDGER
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def _record(directory: Path, **entry) -> dict:
    """Append a decision to the ledger. Each entry carries the hash of the one before it."""
    entries = _ledger(directory)
    body = {"seq": len(entries) + 1, "when": datetime.now().isoformat(timespec="seconds"), **entry,
            "prev": entries[-1]["hash"] if entries else ""}
    body["hash"] = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    with (Path(directory) / LEDGER).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(body, ensure_ascii=False) + "\n")
    return body


def verify_ledger(directory: Path = DEFAULT_KNOWLEDGE_DIR) -> list[str]:
    """Problems in the chain of decisions. An empty list means no decision was edited or removed."""
    problems, previous = [], ""
    for number, entry in enumerate(_ledger(directory), 1):
        body = {key: value for key, value in entry.items() if key != "hash"}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        if entry.get("seq") != number or entry.get("prev") != previous or entry.get("hash") != digest:
            problems.append(f"ledger entry {number} was changed, removed or inserted")
        previous = entry.get("hash", "")
    return problems


def scenario_text(scenario: Scenario) -> str:
    lines = ["  " + " ".join(scenario.tags), f"  Scenario: {scenario.name}"]
    return "\n".join(lines + [f"    {step.keyword} {step.text}" for step in scenario.steps])


def fires(guardrail, text: str) -> bool:
    """Whether a forbid guardrail would reject a scenario given as text."""
    for line in text.splitlines():
        word, _, rest = line.strip().partition(" ")
        if word in KEYWORDS and guardrail.pattern.search(rest):
            return True
    return False


# ---------------- collect: what a run can teach ----------------

def collect(run_dir: Path, knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> list[dict]:
    """Read a finished run and write a proposal for everything it can teach. Changes nothing else."""
    run_dir, knowledge_dir = Path(run_dir), Path(knowledge_dir)
    problems = verify_run(run_dir)
    if problems:
        raise LearningRefused("the run failed the integrity check; nothing is learned from a run that was changed:\n  "
                              + "\n  ".join(problems))
    summary = _json(run_dir / "summary.json")
    run_id = summary["run_id"]
    requirements = {req["id"]: req for req in _yaml(run_dir / "00-intake/spec.yaml")["requirements"]}
    found: list[dict] = []

    def propose(kind: str, key: list[str], item: dict, why: str) -> None:
        found.append({"id": _proposal_id(kind, *key), "kind": kind, "run": run_id, "why": why, "item": item})

    def about(req_ids: list[str]) -> tuple[str, str, list[str]]:
        titles = [requirements[req_id]["title"] for req_id in req_ids if req_id in requirements]
        if not titles:
            return "Designing the scenarios of any requirement.", "", []
        return (f'Designing scenarios for a requirement like "{titles[0]}".', titles[0],
                sorted(set(tokens(" ".join(titles)))))

    # 1. Mistakes the design gate caught: one pitfall per rule and requirement.
    rounds = sorted((run_dir / "01-design").glob("round-*"), key=lambda path: int(path.name.split("-")[1]))
    seen: set[tuple] = set()
    for folder in rounds:
        review = _json(folder / "review.json") if (folder / "review.json").exists() else {"findings": []}
        try:
            scenarios = {s.tc or s.name: s for s in parse((folder / "feature.feature").read_text(encoding="utf-8")).scenarios}
        except (GherkinError, OSError):
            scenarios = {}
        for finding in review["findings"]:
            scenario = scenarios.get(finding["scenario"])
            req_ids = scenario.tagged("REQ-") if scenario else re.findall(r"REQ-\d+", finding["message"])
            if (finding["rule"], tuple(req_ids)) in seen:
                continue
            seen.add((finding["rule"], tuple(req_ids)))
            when, topic, keywords = about(req_ids)
            meaning = DESIGN_RULES.get(finding["rule"], "a guardrail added by the QA")
            propose("pitfall", [finding["rule"], ",".join(req_ids), re.sub(r"\W+", " ", finding["message"]).lower()],
                    {"topic": topic or meaning, "when": when,
                     "mistake": f'The design gate rejected the scenarios ({finding["rule"]}): {finding["message"]}',
                     "instead": f"Before answering, check that {meaning}.",
                     "rule": finding["rule"], "keywords": keywords, "sample": scenario_text(scenario) if scenario else "",
                     "source": f"{run_id}, design {folder.name}"},
                    f'the design gate raised {finding["rule"]} in {folder.name}')

    # 2. Mistakes only a person saw: a bug candidate rejected as a problem of the test or the requirement.
    for path in sorted((run_dir / "12-triage").glob("BUG-???.json")) if (run_dir / "12-triage").is_dir() else []:
        triage = _json(path)
        if triage["decision"] != "REJECTED" or triage["reason"] not in PITFALL_REASONS:
            continue
        candidate = _json(run_dir / f'05-bugs/{triage["bug"]}/candidate.json')
        sample = (run_dir / f'05-bugs/{triage["bug"]}/scenario.feature').read_text(encoding="utf-8")
        when, topic, keywords = about([candidate["requirement"]])
        propose("pitfall", ["triage", run_id, triage["bug"]],
                {"topic": topic, "when": when,
                 "mistake": f'The scenario "{candidate["scenario"]}" failed and the QA rejected the bug candidate as '
                            f'{triage["reason"]}: the scenario expected "{candidate["expected"]}".',
                 "instead": triage["comment"], "rule": "", "keywords": keywords,
                 "sample": "\n".join(sample.splitlines()[2:]), "source": f'{run_id}, {triage["bug"]} rejected by {triage["qa"]}'},
                f'{triage["bug"]} was rejected in triage as {triage["reason"]}')

    # 3. The verdict of the human reviewer: changes requested is a mistake, approval makes the scenarios examples.
    decision = _json(run_dir / "13-review/decision.json") if (run_dir / "13-review/decision.json").exists() else None
    if decision and decision["decision"] == "CHANGES_REQUESTED":
        propose("pitfall", ["review", run_id],
                {"topic": "Pull request sent back by the reviewer", "when": "Designing the scenarios of any requirement.",
                 "mistake": f'The reviewer sent the pull request back: {decision["comment"]}',
                 "instead": decision["comment"], "rule": "", "keywords": sorted(set(tokens(decision["comment"])))[:12],
                 "sample": "", "source": f'{run_id}, review by {decision["reviewer"]}'},
                "the human reviewer requested changes")
    if decision and decision["decision"] == "APPROVED" and rounds:
        final = parse((rounds[-1] / "feature.feature").read_text(encoding="utf-8"))
        verified = sorted((run_dir / "08-verification").glob("round-?.json"))
        if verified and _json(verified[-1])["verdict"] == "VERIFIED":
            known = {str(example["scenario"]).strip() for example in _yaml(knowledge_dir / "examples.yaml").get("examples") or []}
            for scenario in final.scenarios:
                text = scenario_text(scenario)
                req_ids = scenario.tagged("REQ-")
                if scenario.tc not in summary["automated"] or text.strip() in known or req_ids[0] not in requirements:
                    continue
                requirement = requirements[req_ids[0]]
                criteria = [ac["text"] for ac in requirement["acceptance_criteria"] if ac["id"] in scenario.tagged("AC-")]
                propose("example", [text],
                        {"requirement": requirement["title"], "criteria": " ".join(criteria), "level": scenario.level,
                         "techniques": [tag[1:] for tag in scenario.tags if tag[1:] in TECHNIQUES], "scenario": text,
                         "source": f"{run_id}, {scenario.tc}"},
                        f'{scenario.tc} passed, was confirmed, automated and verified, and {decision["reviewer"]} approved the pull request')

    # 4. Whether what the designer was given helped: counted from the first design round only.
    events = [json.loads(line) for line in (run_dir / AUDIT_FILE).read_text(encoding="utf-8").splitlines() if line.strip()]
    first_gate = next((event for event in events if event["event"] == "gate.design"), None)
    if first_gate:
        given = {card for event in events if event["event"] == "knowledge.retrieved" and event["seq"] < first_gate["seq"]
                 and event["data"]["agent"] == "test-designer" for card in event["data"]["cards"]}
        broken = set(first_gate["data"]["rules"])
        enforced = {card.id: set(card.enforced_by) for card in load_knowledge(knowledge_dir).cards.values()}
        deltas = {}
        for card in sorted(given & set(enforced)):
            if first_gate["data"]["verdict"] == "APPROVED":
                deltas[card] = {"helped": 1}
            elif enforced[card] & broken:
                deltas[card] = {"failed": 1}
        if deltas:
            propose("feedback", [run_id], {"deltas": deltas, "source": run_id},
                    f'the first design round was {first_gate["data"]["verdict"]}'
                    + (f' with {sorted(broken)}' if broken else ""))

    decided = {entry["proposal"] for entry in _ledger(knowledge_dir) if entry.get("proposal")}
    folder = knowledge_dir / PROPOSALS
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for proposal in found:
        target = folder / f'{proposal["id"]}.yaml'
        if proposal["id"] in decided or target.exists():
            continue  # already decided, or already waiting for a decision
        header = (f'# Proposed from run {run_id}. It has no effect until a person approves it:\n'
                  f'#   python -m qa_audit learn approve {proposal["id"]} --qa "Your Name"\n'
                  f'#   python -m qa_audit learn reject {proposal["id"]} --qa "Your Name" --comment "..."\n'
                  "# Edit `item` first if the wording is not what you want the agents to read.\n")
        target.write_text(header + yaml.safe_dump(proposal, sort_keys=False, allow_unicode=True, width=100),
                          encoding="utf-8", newline="\n")
        written.append(proposal)
    return written


def pending(knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> list[dict]:
    folder = Path(knowledge_dir) / PROPOSALS
    return [_yaml(path) for path in sorted(folder.glob("P-*.yaml"))] if folder.is_dir() else []


# ---------------- decide: a person, then a regression check ----------------

def _apply(directory: Path, proposal: dict, qa: str) -> str:
    """Write an approved proposal into the knowledge base in `directory`. Returns the id of the new item."""
    item = dict(proposal["item"])
    if proposal["kind"] == "feedback":
        path = directory / "feedback.yaml"
        data = _yaml(path)
        feedback = data.get("feedback") or {}
        for card, delta in item["deltas"].items():
            counts = feedback.setdefault(card, {"helped": 0, "failed": 0})
            for key, value in delta.items():
                counts[key] = counts.get(key, 0) + value
        _write(path, {"feedback": feedback})
        return "feedback"
    name, key, prefix = FILES[proposal["kind"]]
    data = _yaml(directory / name)
    entries = list(data.get(key) or [])
    number = max([int(entry["id"].split("-")[1]) for entry in entries] or [0]) + 1
    entry = {"id": f"{prefix}-{number:03d}", **{k: v for k, v in item.items() if v not in ("", [], None)}, "approved_by": qa}
    _write(directory / name, {key: entries + [entry]})
    return entry["id"]


def _checked_copy(knowledge_dir: Path, change, evals: Path | None):
    """Apply a change to a copy of the knowledge base and check it: the base must still load and
    its retrieval evaluation must still pass. Returns the result of the change and the recall."""
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch) / "knowledge"
        shutil.copytree(knowledge_dir, copy, ignore=shutil.ignore_patterns("index.json"))
        result = change(copy)
        try:
            knowledge = load_knowledge(copy)
        except KnowledgeError as exc:
            raise LearningRefused(f"with this change the knowledge base no longer loads: {exc}") from exc
        report = evaluate(knowledge, evals) if evals and Path(evals).exists() else None
        if report and not report["ok"]:
            lost = "; ".join(f'{failure["id"]} no longer finds {failure["missing"]}' for failure in report["failures"])
            raise LearningRefused(f'with this change retrieval drops to {report["recall"]:.0%}, below the threshold of '
                                  f'{report["threshold"]:.0%}: {lost}. Reword the item or add keywords, then try again')
        return result, (report["recall"] if report else None), knowledge.sha256


def decide(proposal_id: str, qa: str, approve: bool, comment: str = "", knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR,
           evals: Path | None = DEFAULT_EVALS) -> dict:
    """Record a person's decision on a proposal. An approval changes the knowledge base only if the
    regression check passes; a rejection needs a reason and changes nothing."""
    knowledge_dir = Path(knowledge_dir)
    path = knowledge_dir / PROPOSALS / f"{proposal_id}.yaml"
    if not path.exists():
        raise LearningRefused(f"{proposal_id} is not a pending proposal; pending: "
                              f"{[proposal['id'] for proposal in pending(knowledge_dir)] or 'none'}")
    qa = _named_human(qa)
    proposal = _yaml(path)
    if not approve:
        if not comment.strip():
            raise LearningRefused("rejecting a proposal needs a comment saying why")
        entry = _record(knowledge_dir, qa=qa, action="rejected", proposal=proposal_id, kind=proposal["kind"],
                        run=proposal["run"], item="", comment=comment.strip())
        path.unlink()
        return entry
    _, recall, _ = _checked_copy(knowledge_dir, lambda copy: _apply(copy, proposal, qa), evals)
    item_id = _apply(knowledge_dir, proposal, qa)
    path.unlink()
    return _record(knowledge_dir, qa=qa, action="approved", proposal=proposal_id, kind=proposal["kind"],
                   run=proposal["run"], item=item_id, comment=comment.strip(), recall=recall,
                   knowledge_sha256=load_knowledge(knowledge_dir).sha256)


def add_guardrail(qa: str, kind: str, pattern: str, message: str, requirements: tuple[str, ...] = (), origin: str = "",
                  known_good: tuple[Path, ...] = (), knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR,
                  evals: Path | None = DEFAULT_EVALS) -> dict:
    """Add a check to the design gate. It is tested before it is accepted: it must reject the
    mistake it comes from, and it must not reject any scenario that is already known to be good."""
    knowledge_dir = Path(knowledge_dir)
    qa = _named_human(qa)
    existing = list(_yaml(knowledge_dir / "guardrails.yaml").get("guardrails") or [])
    number = max([int(entry["id"][1:]) for entry in existing] or [0]) + 1
    raw = {"id": f"Q{number:03d}", "kind": kind, "pattern": pattern, "message": message,
           **({"requirements": list(requirements)} if requirements else {}), **({"origin": origin} if origin else {}),
           "approved_by": qa}
    try:
        guardrail = parse_guardrail(raw)
    except KnowledgeError as exc:
        raise LearningRefused(str(exc)) from exc

    pitfalls = list(_yaml(knowledge_dir / "pitfalls.yaml").get("pitfalls") or [])
    if origin:
        pitfall = next((entry for entry in pitfalls if entry["id"] == origin), None)
        if pitfall is None:
            raise LearningRefused(f"{origin} is not an approved pitfall; approved: {[entry['id'] for entry in pitfalls] or 'none'}")
        if kind == "forbid" and pitfall.get("sample") and not fires(guardrail, pitfall["sample"]):
            raise LearningRefused(f"the pattern does not match any step of the scenario {origin} was learned from, "
                                  "so it would not have caught the mistake")
    good = [(example["id"], "Feature: example\n\n" + str(example["scenario"]))
            for example in _yaml(knowledge_dir / "examples.yaml").get("examples") or []]
    good += [(Path(path).name, Path(path).read_text(encoding="utf-8")) for path in known_good]
    for name, text in good:
        try:
            findings = guardrail_findings(parse(text), [guardrail])
        except GherkinError:
            continue
        if findings:
            raise LearningRefused(f'the guardrail would reject {name}, which is known to be good '
                                  f'({findings[0]["scenario"]}: {findings[0]["message"]}). Narrow the pattern')

    def change(directory: Path) -> None:
        _write(directory / "guardrails.yaml", {"guardrails": existing + [raw]})
        if origin:  # the pitfall now names the rule that enforces it
            linked = [entry | {"rule": raw["id"]} if entry["id"] == origin and not entry.get("rule") else entry
                      for entry in pitfalls]
            _write(directory / "pitfalls.yaml", {"pitfalls": linked})

    _, recall, _ = _checked_copy(knowledge_dir, change, evals)
    change(knowledge_dir)
    return _record(knowledge_dir, qa=qa, action="guardrail-added", proposal="", kind="guardrail", run="", item=raw["id"],
                   comment=f"{kind} /{pattern}/: {message}", recall=recall, checked_against=[name for name, _ in good],
                   knowledge_sha256=load_knowledge(knowledge_dir).sha256)


def status(knowledge_dir: Path = DEFAULT_KNOWLEDGE_DIR) -> dict:
    knowledge = load_knowledge(knowledge_dir)
    ledger = _ledger(knowledge_dir)
    return {**knowledge.record(), "pending": [(p["id"], p["kind"], p["why"]) for p in pending(knowledge_dir)],
            "decisions": len(ledger), "ledger_problems": verify_ledger(knowledge_dir),
            "feedback": {card: counts | {"boost": round(knowledge.boost(card), 2)} for card, counts in knowledge.feedback.items()},
            "last": ledger[-5:]}
