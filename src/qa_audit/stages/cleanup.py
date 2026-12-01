"""Stage 8: test data cleanup, done by one actor and verified by another.

The janitor deletes the rows this run created, following the cleanup rules in the spec. The
cleanup auditor then checks the database on its own, through a read-only connection: no row
carrying the run tag anywhere, and every table back to the size it had before the run. What
stays is the documentation of the tests (the run directory); what goes is the data.

Both always run, including on a blocked run: a run that fails still has to clean up after itself.
"""
import json

from .. import database
from ..context import Context, StageBlocked, block

JANITOR, AUDITOR = "test-data-janitor", "cleanup-auditor"
BASELINE = "00-intake/db-baseline.json"


def make_janitor(ctx: Context):
    def test_data_janitor(state: dict) -> dict:
        if ctx.spec.database is None:
            ctx.audit.record(JANITOR, "cleanup.skipped", reason="the spec declares no database")
            return {}
        try:
            created = database.find_tagged(ctx.spec.database, ctx.tag)
            deleted = database.delete_tagged(ctx.spec.database, list(ctx.spec.cleanup), ctx.tag)
        except Exception as exc:
            raise StageBlocked(JANITOR, f"cleanup failed: {type(exc).__name__}: {exc}") from exc
        report = {"run_tag": ctx.tag, "rows_created_by_the_run": created, "deleted": deleted}
        ctx.store.write_json(JANITOR, "08-cleanup/cleanup.json", report)
        ctx.audit.record(JANITOR, "cleanup.done", created=sum(created.values()),
                         deleted=sum(rule["deleted"] for rule in deleted))
        return {"cleanup": report}

    return test_data_janitor


def make_cleanup_auditor(ctx: Context):
    def cleanup_auditor(state: dict) -> dict:
        if ctx.spec.database is None:
            return {}
        baseline = json.loads(ctx.store.read(BASELINE))
        leftovers = database.find_tagged(ctx.spec.database, ctx.tag)
        after = database.snapshot(ctx.spec.database)
        findings = [f"{table}: {count} row(s) created by this run are still in the database"
                    for table, count in leftovers.items()]
        findings += [f"{table}: {baseline.get(table, 0)} row(s) before the run, {after.get(table, 0)} after"
                     for table in sorted(set(baseline) | set(after))
                     if baseline.get(table, 0) != after.get(table, 0) and table not in leftovers]
        verdict = "DIRTY" if findings else "CLEAN"
        audit = {"run_tag": ctx.tag, "verdict": verdict, "rows_before_the_run": baseline, "rows_after_cleanup": after,
                 "leftovers": leftovers, "findings": findings}
        ctx.store.write_json(AUDITOR, "08-cleanup/audit.json", audit)
        ctx.audit.record(AUDITOR, "gate.cleanup", verdict=verdict, leftovers=leftovers)
        if findings:
            reason = ("test data was left in the database (" + "; ".join(findings)
                      + "). Declare the table under database.cleanup in the spec, remove the rows, and rerun")
            return {"cleanup_audit": audit} | block(ctx, state, AUDITOR, reason)
        return {"cleanup_audit": audit}

    return cleanup_auditor
