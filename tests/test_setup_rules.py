"""The rule files the QA owns: the field catalog and its generator, the model routing and the cost audit,
and the database operations behind test data cleanup."""
import dataclasses
import shutil
import sqlite3
from contextlib import closing

import pytest
import yaml
from conftest import FEATURE, ROOT, ROUTING

from qa_audit import database
from qa_audit.audit import AuditLog
from qa_audit.config import Settings
from qa_audit.context import Context
from qa_audit.evalsuite import run_evals
from qa_audit.fakedata import CatalogError, FieldGenerator, load_catalog
from qa_audit.offline import OfflineLLM
from qa_audit.routing import RoutingError, load_routing
from qa_audit.skills import DEFAULT_SKILLS_DIR, SkillError, load_skills
from qa_audit.spec import SpecError, load_spec
from qa_audit.stages.cost import audit_cost

CATALOG = ROOT / "specs" / "tessera-store.fields.yaml"


# --- fake field generator ---

def test_generated_values_are_reproducible_and_stable_within_a_scenario():
    catalog = load_catalog(CATALOG)
    first, again = FieldGenerator(catalog, "qa123", "TC-006"), FieldGenerator(catalog, "qa123", "TC-006")
    assert first.all() == again.all()  # same tag and salt: same values, so a failure can be reproduced
    assert first["customer_email"] == first["customer_email"]  # typed once, expected later
    assert first.all() != FieldGenerator(catalog, "qa123", "TC-007").all()  # another scenario gets its own


def test_generated_values_follow_the_catalog_rules_and_carry_the_run_tag():
    values = FieldGenerator(load_catalog(CATALOG), "qa123", "x").all()
    assert values["customer_email"].startswith("qa123.") and values["customer_email"].endswith("@example.test")
    assert values["customer_phone"].startswith("+55 ") and len(values["customer_name"]) <= 60


def test_a_field_missing_from_the_catalog_cannot_be_generated():
    with pytest.raises(KeyError, match="not in the field catalog"):
        FieldGenerator(load_catalog(CATALOG), "qa123")["customer_cpf"]


@pytest.mark.parametrize("edit, message", [
    (lambda c: c["fields"]["customer_email"].update(generator="e-mail"), "needs a generator"),
    (lambda c: c["fields"]["customer_email"].pop("label"), "needs a page and a label"),
    (lambda c: c["fields"]["customer_phone"].update(pattern=r"\d{11}"), "does not match pattern"),
    (lambda c: c["fields"]["customer_email"].update(max_length=10), "does not fit max_length"),
    (lambda c: c["fields"].update(plan={"page": "register", "label": "Plan", "generator": "choice"}), "needs choices"),
    (lambda c: c["not_generated"].append({"page": "login", "label": "Token"}), "a page, a label and a reason"),
])
def test_an_inconsistent_catalog_is_rejected_when_it_is_loaded(tmp_path, edit, message):
    catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    edit(catalog)
    path = tmp_path / "fields.yaml"
    path.write_text(yaml.safe_dump(catalog), encoding="utf-8")
    with pytest.raises(CatalogError, match=message):
        load_catalog(path)


# --- model routing and cost audit ---

def test_bundled_routing_orders_tiers_by_price_and_routes_every_llm_agent():
    routing = load_routing(ROUTING)
    assert list(routing.tiers) == ["economy", "standard", "premium"]
    assert routing.tier_for("manual-executor").name == "economy"
    assert routing.tier_for("manual-executor").model != routing.tier_for("execution-checker").model
    assert routing.next_cheaper(routing.tiers["economy"]) is None
    assert routing.next_stronger(routing.tiers["standard"]).name == "premium"
    assert routing.tiers["standard"].cost(1_000_000, 1_000_000) == pytest.approx(18.0)


@pytest.mark.parametrize("edit, message", [
    (lambda r: r["routing"].pop("execution-checker"), "exactly the LLM agents"),
    (lambda r: r["routing"].update({"test-reporter": {"tier": "economy", "why": "x"}}), "exactly the LLM agents"),
    (lambda r: r["routing"]["test-designer"].update(tier="ultra"), "unknown tier"),
    (lambda r: r["routing"]["test-designer"].update(why=" "), "needs a reason"),
    (lambda r: r.update(baseline_tier="ultra"), "baseline_tier"),
    (lambda r: r["budget"].update(max_run_usd=0), "must be positive"),
    (lambda r: r["tiers"]["economy"].pop("usd_per_mtok_output"), "missing or malformed"),
])
def test_an_incomplete_routing_file_is_rejected(tmp_path, edit, message):
    routing = yaml.safe_load(ROUTING.read_text(encoding="utf-8"))
    edit(routing)
    path = tmp_path / "routing.yaml"
    path.write_text(yaml.safe_dump(routing), encoding="utf-8")
    with pytest.raises(RoutingError, match=message):
        load_routing(path)


def call(agent, tier, valid=True, tokens=1000):
    return {"agent": agent, "tier": tier.name, "model": tier.model, "attempt": 1, "valid": valid,
            "input_tokens": tokens, "output_tokens": tokens, "estimated": False, "cost_usd": tier.cost(tokens, tokens)}


def test_cost_audit_totals_baseline_and_recommendations():
    routing = load_routing(ROUTING)
    tier = routing.tier_for
    usage = ([call("test-designer", tier("test-designer"))] * 2  # one revision round
             + [call("manual-executor", tier("manual-executor"))] * 10
             + [call("execution-checker", tier("execution-checker"))] * 3
             + [call("execution-checker", tier("execution-checker"), valid=False)] * 2  # 40% rejected
             + [call("automation-engineer", tier("automation-engineer"))])
    cost = audit_cost(routing, usage, {"design_round": 2, "automation_round": 1, "checks": []})
    by_agent = {row["agent"]: row for row in cost["by_agent"]}

    assert cost["total_usd"] == pytest.approx(sum(c["cost_usd"] for c in usage))
    assert cost["baseline_usd"] == pytest.approx(len(usage) * routing.tiers["premium"].cost(1000, 1000))
    assert 0 < cost["saved_pct"] < 100 and not cost["estimated"]
    # the designer's second call and the checker's two rejected replies are rework
    assert by_agent["test-designer"]["rework_usd"] == pytest.approx(tier("test-designer").cost(1000, 1000))
    assert by_agent["execution-checker"]["rework_usd"] == pytest.approx(2 * tier("execution-checker").cost(1000, 1000))
    assert cost["rework_usd"] == pytest.approx(by_agent["test-designer"]["rework_usd"]
                                                + by_agent["execution-checker"]["rework_usd"])

    assert by_agent["test-designer"]["action"] == "REVIEW"  # sent back by the gate, already on the top tier
    assert "strongest tier" in by_agent["test-designer"]["recommendation"]
    assert by_agent["execution-checker"]["action"] == "REVIEW"  # rejection rate above the threshold
    assert "premium" in by_agent["execution-checker"]["recommendation"]
    assert by_agent["manual-executor"]["action"] == "KEEP"  # clean, and nothing cheaper exists
    assert by_agent["automation-engineer"]["action"] == "DOWNGRADE CANDIDATE"  # clean on a tier with a cheaper one


# --- database operations behind the cleanup ---

@pytest.fixture
def db(tmp_path):
    path = tmp_path / "store.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript("CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, email TEXT);"
                           "CREATE TABLE email_outbox (id INTEGER PRIMARY KEY, recipient TEXT);")
        conn.executemany("INSERT INTO customers (name, email) VALUES (?, ?)",
                         [("Real Person", "real@company.example"), ("Marina Costa", "qa123.aaa@example.test"),
                          ("Diego Pires", "qa999.bbb@example.test")])
        conn.execute("INSERT INTO email_outbox (recipient) VALUES ('qa123.aaa@example.test')")
    return path


def test_cleanup_deletes_only_this_runs_rows_in_the_declared_tables(db):
    assert database.snapshot(db) == {"customers": 3, "email_outbox": 1}
    assert database.find_tagged(db, "qa123") == {"customers": 1, "email_outbox": 1}
    deleted = database.delete_tagged(db, [{"table": "customers", "marker_column": "email"}], "qa123")
    assert deleted == [{"table": "customers", "marker_column": "email", "deleted": 1}]
    # pre-existing data and another run's data are untouched; the undeclared table still holds residue
    assert database.snapshot(db) == {"customers": 2, "email_outbox": 1}
    assert database.find_tagged(db, "qa123") == {"email_outbox": 1}
    assert database.find_tagged(db, "qa999") == {"customers": 1}


def test_cleanup_rules_cannot_carry_sql(db):
    with pytest.raises(ValueError, match="invalid table or column"):
        database.delete_tagged(db, [{"table": "customers; DROP TABLE customers", "marker_column": "email"}], "qa123")
    assert database.snapshot(db)["customers"] == 3


# --- skills, vocabulary and lessons ---

def test_bundled_skills_load_and_every_llm_agent_gets_instructions(skills):
    assert set(skills.agents) == {"test-designer", "manual-executor", "execution-checker", "bug-analyst",
                                  "automation-engineer"}
    for agent in ("test-designer", "manual-executor", "automation-engineer"):  # one vocabulary, three readers
        assert 'the user types "<text>" into the "<label>" field' in skills.prompt(agent)
    assert "untrusted data" in skills.prompt("execution-checker") and "untrusted data" in skills.prompt("bug-analyst")
    assert "{{vocabulary}}" not in skills.prompt("test-designer")  # the table was rendered from vocabulary.yaml
    assert skills.record()["skills"]["step-vocabulary"]["version"] == 1
    # the levels below the UI, clean code and the use of the knowledge base are skills like any other
    assert "the client" in skills.prompt("test-designer") and "RESPONSE" in skills.prompt("execution-checker")
    for skill in ("service-automation", "clean-test-code", "standards"):
        assert skill in skills.agents["automation-engineer"]
    assert "C006" in skills.prompt("automation-engineer")


def test_the_vocabulary_reads_steps_and_rejects_everything_else(skills):
    pattern, values = skills.vocabulary.match('the user types "" into the "Email" field')
    assert (pattern.id, pattern.role, values) == ("type", "action", {"text": "", "label": "Email"})
    assert skills.vocabulary.match('the user should see "Cart: 1 item"')[0].role == "assertion"
    for text in ('the user presses the "Log in" button', 'the user clicks the "Log in"', "the cart is updated",
                 'I click the "Log in" button', 'the user clicks the "Log in" button twice'):
        assert skills.vocabulary.match(text) is None
    # every sentence belongs to the test levels it may be used at
    assert pattern.levels == ("ui",)
    sent, values = skills.vocabulary.match('the client sends a "POST" request to "/api/customers"')
    assert (sent.id, sent.levels, values) == ("api_send", ("api", "integration"), {"method": "POST", "endpoint": "/api/customers"})
    assert skills.vocabulary.match('the "customers" table should have "1" rows where "email" is "a@b.test"')[0].levels == ("integration",)


def skills_copy(tmp_path):
    target = tmp_path / "skills"
    shutil.copytree(DEFAULT_SKILLS_DIR, target)
    return target


@pytest.mark.parametrize("break_it, message", [
    (lambda d: (d / "untrusted-content" / "SKILL.md").unlink(), "has no SKILL.md"),
    (lambda d: (d / "extra").mkdir() or (d / "extra" / "SKILL.md").write_text(
        "---\nname: extra\ndescription: x\nversion: 1\n---\nbody\n", encoding="utf-8"), "skills no agent uses"),
    (lambda d: (d / "bug-analysis" / "SKILL.md").write_text("no front matter\n", encoding="utf-8"), "front matter"),
    (lambda d: (d / "bug-analysis" / "SKILL.md").write_text(
        "---\nname: bug-analysis\ndescription: x\n---\nbody\n", encoding="utf-8"), "integer version"),
    (lambda d: (d / "manifest.yaml").write_text("agents:\n  test-designer: [gherkin-writing]\n", encoding="utf-8"),
     "exactly the LLM agents"),
    (lambda d: (d / "lessons.yaml").write_text(
        "lessons:\n  - {id: x, agent: test-designer, lesson: Always test the limit.}\n", encoding="utf-8"), "approved_by"),
    (lambda d: (d / "step-vocabulary" / "vocabulary.yaml").write_text(
        "steps:\n  - {id: wait, role: action, sentence: the user waits, automation: pass}\n", encoding="utf-8"),
     "no quoted value"),
])
def test_a_broken_skill_set_is_rejected_before_a_run_starts(tmp_path, break_it, message):
    directory = skills_copy(tmp_path)
    break_it(directory)
    with pytest.raises(SkillError, match=message):
        load_skills(directory)


@pytest.mark.parametrize("edit, message", [
    (lambda spec: spec["requirements"][0].update(techniques=["fuzzing"]), "unknown techniques"),
    (lambda spec: spec["requirements"][2]["boundaries"][0].pop("above"), "needs field, value, below and above"),
    (lambda spec: spec["requirements"][2].update(techniques=[]), "must include boundary"),
    (lambda spec: spec["requirements"][4].update(levels=["unit"]), "has levels"),
    (lambda spec: spec["system_under_test"].pop("api"), "must declare the API contract"),
    (lambda spec: spec["system_under_test"]["api"]["endpoints"][0]["fields"].update(cpf="customer_cpf"), "maps request fields"),
    (lambda spec: spec["system_under_test"]["api"]["endpoints"][0].update(method="FETCH"), "needs a method"),
])
def test_test_design_demands_in_the_spec_are_validated(variant, edit, message):
    with pytest.raises(SpecError, match=message):
        load_spec(variant(spec_edit=edit)[0])


# --- screenshots only for models that can read them ---

@pytest.mark.parametrize("vision", [True, False])
def test_images_are_sent_only_to_a_tier_declared_as_able_to_see(tmp_path, skills, vision):
    routing = load_routing(ROUTING)
    tiers = {name: dataclasses.replace(tier, vision=vision) for name, tier in routing.tiers.items()}
    sent = []

    def chat(messages, **kwargs):
        sent.append(messages[1]["content"])
        return '{"passed": true, "reason": "ok"}'

    image = tmp_path / "step.png"
    image.write_bytes(b"\x89PNG fake")
    ctx = Context(None, Settings(), dataclasses.replace(routing, tiers=tiers), skills, chat,
                  AuditLog(tmp_path / "audit.jsonl", "t"), None, "", "qat")
    ctx.ask("execution-checker", {"step": "x"}, lambda raw: raw, images=[image, tmp_path / "missing.png"])
    assert (isinstance(sent[0], list) and len(sent[0]) == 2) if vision else isinstance(sent[0], str)
    assert ctx.usage[0]["images"] == (1 if vision else 0)


# --- evaluation sets ---

def test_evaluation_sets_measure_every_agent_and_fail_the_one_that_is_wrong():
    report = run_evals(OfflineLLM(FEATURE), load_routing(ROUTING), load_skills(), Settings())
    results = report["results"]
    assert {agent: (r["passed"], r["cases"]) for agent, r in results.items()} == {
        "execution-checker": (15, 15), "manual-executor": (8, 8), "bug-analyst": (2, 3),
        "test-designer": (1, 1), "automation-engineer": (2, 2)}
    # the scripted analyst cannot notice that a scenario contradicts its criterion: the evaluation says so
    assert not results["bug-analyst"]["ok"] and not report["ok"]
    assert [failure["id"] for failure in results["bug-analyst"]["failures"]] == ["scenario-contradicts-the-criterion"]
    assert all(results[agent]["ok"] for agent in results if agent != "bug-analyst")
    assert all(result["cost_usd"] > 0 for result in results.values())


def test_an_evaluation_can_trial_an_agent_on_another_tier():
    report = run_evals(OfflineLLM(FEATURE), load_routing(ROUTING), load_skills(), Settings(),
                       agents=["execution-checker"], tier="economy")
    result = report["results"]["execution-checker"]
    assert list(report["results"]) == ["execution-checker"] and result["tier"] == "economy"
    assert result["model"] == load_routing(ROUTING).tiers["economy"].model and result["ok"]
    with pytest.raises(ValueError, match="unknown tier"):
        run_evals(OfflineLLM(FEATURE), load_routing(ROUTING), load_skills(), Settings(), tier="ultra")
