"""The rule files the QA owns: the field catalog and its generator, the model routing and the cost audit,
and the database operations behind test data cleanup."""
import sqlite3
from contextlib import closing

import pytest
import yaml
from conftest import ROOT, ROUTING

from qa_audit import database
from qa_audit.fakedata import CatalogError, FieldGenerator, load_catalog
from qa_audit.routing import RoutingError, load_routing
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
