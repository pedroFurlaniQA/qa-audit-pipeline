"""Model routing: which model each agent uses, what it costs, and the budget of a run."""
from dataclasses import dataclass
from pathlib import Path

import yaml

from .agents import AGENTS


class RoutingError(ValueError):
    pass


@dataclass(frozen=True)
class Tier:
    name: str
    model: str
    usd_per_mtok_input: float
    usd_per_mtok_output: float
    vision: bool = False  # the model can read screenshots

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.usd_per_mtok_input + output_tokens * self.usd_per_mtok_output) / 1_000_000


@dataclass(frozen=True)
class Routing:
    path: Path
    tiers: dict[str, Tier]  # cheapest first
    routes: dict[str, dict]  # agent -> {tier, why}
    baseline: str
    max_run_usd: float

    def tier_for(self, agent: str) -> Tier:
        return self.tiers[self.routes[agent]["tier"]]

    def next_cheaper(self, tier: Tier) -> Tier | None:
        names = list(self.tiers)
        position = names.index(tier.name)
        return self.tiers[names[position - 1]] if position > 0 else None

    def next_stronger(self, tier: Tier) -> Tier | None:
        names = list(self.tiers)
        position = names.index(tier.name)
        return self.tiers[names[position + 1]] if position + 1 < len(names) else None


def load_routing(path: Path) -> Routing:
    path = Path(path).resolve()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        tiers = [Tier(name, str(tier["model"]), float(tier["usd_per_mtok_input"]), float(tier["usd_per_mtok_output"]),
                      bool(tier.get("vision", False)))
                 for name, tier in raw["tiers"].items()]
        routes = {agent: {"tier": route["tier"], "why": str(route["why"])} for agent, route in raw["routing"].items()}
        baseline = raw["baseline_tier"]
        max_run_usd = float(raw["budget"]["max_run_usd"])
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RoutingError(f"{path.name}: missing or malformed field {exc}") from exc
    tiers.sort(key=lambda tier: tier.usd_per_mtok_input + tier.usd_per_mtok_output)
    by_name = {tier.name: tier for tier in tiers}
    llm_agents = {agent.id for agent in AGENTS.values() if agent.kind == "llm"}
    if set(routes) != llm_agents:
        raise RoutingError(f"{path.name}: routing must name exactly the LLM agents {sorted(llm_agents)}, "
                           f"got {sorted(routes)}")
    for agent, route in routes.items():
        if route["tier"] not in by_name:
            raise RoutingError(f"{path.name}: {agent} uses unknown tier {route['tier']!r}")
        if not route["why"].strip():
            raise RoutingError(f"{path.name}: {agent} needs a reason (why) for its tier")
    if baseline not in by_name:
        raise RoutingError(f"{path.name}: baseline_tier {baseline!r} is not a tier")
    if max_run_usd <= 0:
        raise RoutingError(f"{path.name}: budget.max_run_usd must be positive")
    return Routing(path, by_name, routes, baseline, max_run_usd)
