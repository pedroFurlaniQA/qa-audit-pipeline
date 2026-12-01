"""Stage 2, below the user interface: the API executor and the integration executor.

A UI step needs a model to find the element a sentence names. A service step does not: the
sentence already says which field to set, which endpoint to call and what to compare, so these
two executors are deterministic code. No model call, no tokens, and nothing to hallucinate.

The control that matters is kept: every step leaves evidence (the HTTP exchange, or the query
and its row count), and the execution checker re-judges each expected result from that
evidence alone, without seeing the verdict recorded here.

- api-executor: scenarios tagged @api. Sends requests, compares status and response fields.
- integration-executor: scenarios tagged @integration. The same, plus read-only checks of what
  the service stored in the database, which is how the backend's side effects are verified.
"""
import json
import urllib.error
import urllib.request

from ..context import Context
from ..database import count_where

ACTORS = {"api": "api-executor", "integration": "integration-executor"}


class ServiceSession:
    """One scenario's conversation with the service: the fields set so far and the last exchange."""

    def __init__(self, ctx: Context, fake, level: str):
        self.ctx, self.fake, self.level = ctx, fake, level
        self.fields: dict[str, str] = {}
        self.shown: dict[str, str] = {}  # the same fields as written in the scenario: placeholders, not values
        self.status: int | None = None
        self.body: object = None
        self.exchange = "No request has been sent yet."

    def _send(self, method: str, path: str) -> None:
        data = json.dumps(self.fields).encode("utf-8") if method != "GET" else None
        request = urllib.request.Request(self.ctx.base_url + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                self.status, text = response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:  # a 4xx or 5xx answer is a result, not a failure to execute
            self.status, text = error.code, error.read().decode("utf-8", "replace")
        try:
            self.body = json.loads(text)
        except ValueError:
            self.body = None
        sent = json.dumps(self.fields, ensure_ascii=False) if data else "(no body)"
        self.exchange = f"REQUEST {method} {path}\n{sent}\nRESPONSE {self.status}\n{text.strip()[:2000]}"

    def perform(self, step: dict) -> dict:
        """Execute one step. Returns {status, detail, evidence} and, for an action, what was done."""
        matched = self.ctx.skills.vocabulary.match(step["text"])
        if matched is None or self.level not in matched[0].levels:
            return {"status": "error", "detail": f"not a step of the {self.level} level", "evidence": self.exchange}
        pattern, values = matched
        resolve = self.ctx.spec.resolve
        try:
            if pattern.id == "api_field":
                self.fields[values["field"]] = resolve(values["text"], self.fake)
                self.shown[values["field"]] = values["text"]
                return {"status": "done", "detail": f'request field "{values["field"]}" set',
                        "action": {"action": "set_field", "field": values["field"], "text": values["text"]},
                        "evidence": "REQUEST FIELDS SET SO FAR\n" + json.dumps(self.fields, ensure_ascii=False)}
            if pattern.id == "api_send":
                if self.ctx.spec.endpoint(values["method"], values["endpoint"]) is None:
                    return {"status": "error", "detail": f'{values["method"]} {values["endpoint"]} is not in the API contract',
                            "evidence": self.exchange}
                self._send(values["method"], values["endpoint"])
                return {"status": "done", "detail": f"the service answered {self.status}",
                        "action": {"action": "request", "method": values["method"], "path": values["endpoint"]},
                        "evidence": self.exchange}
            expected = resolve(values["expected"], self.fake)
            if pattern.id == "db_rows":
                value = resolve(values["value"], self.fake)
                rows = count_where(self.ctx.spec.database, values["table"], values["column"], value)
                return {"status": "passed" if str(rows) == expected else "failed",
                        "detail": f'{rows} rows in "{values["table"]}" where "{values["column"]}" is "{value}"',
                        "evidence": f'QUERY {values["table"]} WHERE {values["column"]} = "{value}"\nROWS {rows}'}
            if self.status is None:
                return {"status": "error", "detail": "an expected result about the response comes before any request",
                        "evidence": self.exchange}
            if pattern.id == "api_status":
                return {"status": "passed" if str(self.status) == expected else "failed",
                        "detail": f"the response status is {self.status}", "evidence": self.exchange}
            actual = self.body.get(values["field"]) if isinstance(self.body, dict) else None
            shown = "absent" if actual is None else f'"{actual}"'
            return {"status": "passed" if actual is not None and str(actual) == expected else "failed",
                    "detail": f'the response field "{values["field"]}" is {shown}', "evidence": self.exchange}
        except Exception as exc:  # the service or the database could not be reached: the step did not execute
            return {"status": "error", "detail": f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}",
                    "evidence": self.exchange}


def execute_scenario(ctx: Context, scenario: dict) -> dict:
    tc, level = scenario["tc"], scenario["level"]
    actor = ACTORS[level]
    session = ServiceSession(ctx, ctx.fake(tc), level)
    steps: list[dict] = []
    verdict = "passed"
    ctx.audit.record(actor, "execution.started", tc=tc, level=level)
    for step in scenario["steps"]:
        record = {**step, "status": "skipped"}
        steps.append(record)
        if verdict != "passed":
            continue  # the scenario already failed or got blocked; the rest is not executed
        if step["kind"] == "then":  # an expected result is judged against the generated value itself
            record["resolved"] = ctx.spec.resolve(step["text"], session.fake, test_data=False)
        outcome = session.perform(step)
        evidence = outcome.pop("evidence")
        record.update(outcome)
        record["snapshot"] = ctx.store.write(actor, f"02-manual/{tc}/step-{step['index']:02d}.txt", evidence + "\n")
        if record["status"] == "failed":
            verdict = "failed"
        elif record["status"] == "error":
            verdict = "blocked"
    error = next((step["detail"] for step in steps if step["status"] == "error"), "")
    execution = {"tc": tc, "name": scenario["name"], "level": level, "executed_by": actor, "verdict": verdict,
                 "error": error, "steps": steps}
    ctx.store.write_json(actor, f"02-manual/{tc}/execution.json", execution)
    ctx.audit.record(actor, "execution.finished", tc=tc, verdict=verdict)
    return execution


def make_service_executor(ctx: Context):
    def service_executor(state: dict) -> dict:
        return {"executions": [execute_scenario(ctx, state["scenario"])]}

    return service_executor
