"""Skills: what each LLM agent knows, as versioned files the QA engineer owns.

An agent's instructions are its skills (skills/manifest.yaml), concatenated, plus the approved
lessons that apply to it. Nothing an agent is told lives in Python code. The step vocabulary
is data (skills/step-vocabulary/vocabulary.yaml) from which the skill text, the design gate
and the offline stand-in are all derived, so there is one definition of what a step means.
"""
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from .agents import AGENTS

DEFAULT_SKILLS_DIR = Path(__file__).resolve().parents[2] / "skills"
LEVELS = ("ui", "api", "integration")  # test levels a scenario can be written at
_SLOT = re.compile(r'"<(\w+)>"')


class SkillError(ValueError):
    pass


@dataclass(frozen=True)
class StepPattern:
    id: str
    role: str  # "action" (Given/When) or "assertion" (Then)
    sentence: str
    automation: str
    regex: re.Pattern
    levels: tuple[str, ...] = ("ui",)  # the test levels the sentence may be used at


class Vocabulary:
    def __init__(self, patterns: list[StepPattern]):
        self.patterns = patterns

    def match(self, text: str) -> tuple[StepPattern, dict[str, str]] | None:
        """The vocabulary sentence a step is written in, and its quoted values. None if it is not one."""
        for pattern in self.patterns:
            found = pattern.regex.fullmatch(text.strip())
            if found:
                return pattern, found.groupdict()
        return None

    def table(self) -> str:
        rows = ["| Level | Step | Sentence | In an automated test |", "|---|---|---|---|"]
        rows += [f'| {", ".join(p.levels)} | {"Given / When" if p.role == "action" else "Then"} | `{p.sentence}` '
                 f'| `{p.automation}` |' for p in self.patterns]
        return "\n".join(rows)


def load_vocabulary(path: Path) -> Vocabulary:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    patterns = []
    for step in raw.get("steps") or []:
        try:
            identifier, role, sentence, automation = step["id"], step["role"], step["sentence"], step["automation"]
        except (KeyError, TypeError) as exc:
            raise SkillError(f"{path}: every step needs id, role, sentence and automation ({exc})") from exc
        if role not in ("action", "assertion"):
            raise SkillError(f"{path}: {identifier} has role {role!r}; use action or assertion")
        levels = tuple(step.get("levels") or ("ui",))
        if not set(levels) <= set(LEVELS):
            raise SkillError(f"{path}: {identifier} has levels {list(levels)}; use {LEVELS}")
        if not _SLOT.search(sentence):
            raise SkillError(f'{path}: {identifier} has no quoted value such as "<name>" in its sentence')
        regex, position = "", 0
        for slot in _SLOT.finditer(sentence):  # literal text between the quoted values, values as named groups
            quantifier = ".*?" if slot.group(1) == "text" else ".+?"
            regex += re.escape(sentence[position:slot.start()]) + f'"(?P<{slot.group(1)}>{quantifier})"'
            position = slot.end()
        patterns.append(StepPattern(identifier, role, sentence, automation,
                                    re.compile(regex + re.escape(sentence[position:])), levels))
    if not patterns:
        raise SkillError(f"{path}: the vocabulary has no steps")
    return Vocabulary(patterns)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    version: int
    body: str
    sha256: str


@dataclass(frozen=True)
class SkillSet:
    directory: Path
    skills: dict[str, Skill]
    agents: dict[str, tuple[str, ...]]  # agent id -> the skills it loads, in order
    vocabulary: Vocabulary
    lessons: tuple[dict, ...]  # {id, agent, lesson, source, approved_by}
    lessons_sha256: str

    def prompt(self, agent: str) -> str:
        """The complete instructions of an agent."""
        parts = [f"# Skill: {name}\n\n{self.skills[name].body}" for name in self.agents[agent]]
        lessons = [lesson for lesson in self.lessons if lesson["agent"] == agent]
        if lessons:
            parts.append("# Lessons from earlier runs, approved by the QA engineer\n\n"
                         "Each of these corrected a real mistake. Apply them.\n\n"
                         + "\n".join(f'- {lesson["lesson"]}' for lesson in lessons))
        return "\n\n".join(parts)

    def record(self) -> dict:
        """What goes into the audit trail: the exact version of everything the agents were told."""
        return {"skills": {name: {"version": skill.version, "sha256": skill.sha256}
                           for name, skill in sorted(self.skills.items())},
                "agent_skills": {agent: list(names) for agent, names in self.agents.items()},
                "lessons": len(self.lessons), "lessons_sha256": self.lessons_sha256}


def _load_skill(path: Path, vocabulary: Vocabulary) -> Skill:
    text = path.read_text(encoding="utf-8")
    parts = text.split("---", 2)
    if len(parts) != 3 or parts[0].strip():
        raise SkillError(f"{path}: a skill starts with front matter between two --- lines")
    meta = yaml.safe_load(parts[1]) or {}
    body = parts[2].strip()
    if meta.get("name") != path.parent.name:
        raise SkillError(f"{path}: name must be {path.parent.name!r}, the name of its folder")
    if not meta.get("description") or not isinstance(meta.get("version"), int) or not body:
        raise SkillError(f"{path}: a skill needs a description, an integer version and a body")
    body = body.replace("{{vocabulary}}", vocabulary.table())
    return Skill(meta["name"], str(meta["description"]), meta["version"], body,
                 hashlib.sha256(body.encode("utf-8")).hexdigest())


def load_skills(directory: Path = DEFAULT_SKILLS_DIR) -> SkillSet:
    directory = Path(directory).resolve()
    vocabulary = load_vocabulary(directory / "step-vocabulary" / "vocabulary.yaml")
    skills = {path.parent.name: _load_skill(path, vocabulary) for path in sorted(directory.glob("*/SKILL.md"))}
    manifest = yaml.safe_load((directory / "manifest.yaml").read_text(encoding="utf-8")) or {}
    agents = {agent: tuple(names or ()) for agent, names in (manifest.get("agents") or {}).items()}
    llm_agents = {agent.id for agent in AGENTS.values() if agent.kind == "llm"}
    if set(agents) != llm_agents:
        raise SkillError(f"manifest.yaml must list exactly the LLM agents {sorted(llm_agents)}, got {sorted(agents)}")
    for agent, names in agents.items():
        if not names:
            raise SkillError(f"manifest.yaml: {agent} has no skills")
        for name in names:
            if name not in skills:
                raise SkillError(f"manifest.yaml: {agent} uses skill {name!r}, which has no SKILL.md")
    unused = set(skills) - {name for names in agents.values() for name in names}
    if unused:
        raise SkillError(f"skills no agent uses: {sorted(unused)}. Add them to manifest.yaml or delete them")

    lessons_path = directory / "lessons.yaml"
    lessons_text = lessons_path.read_text(encoding="utf-8") if lessons_path.exists() else ""
    lessons = tuple((yaml.safe_load(lessons_text) or {}).get("lessons") or ())
    for lesson in lessons:
        if lesson.get("agent") not in llm_agents or not str(lesson.get("lesson", "")).strip() or not lesson.get("id"):
            raise SkillError(f"lessons.yaml: every lesson needs an id, an LLM agent and a text ({lesson})")
        if not lesson.get("approved_by"):
            raise SkillError(f'lessons.yaml: lesson {lesson["id"]} has no approved_by; only approved lessons are loaded')
    return SkillSet(directory, skills, agents, vocabulary, lessons,
                    hashlib.sha256(lessons_text.encode("utf-8")).hexdigest())
