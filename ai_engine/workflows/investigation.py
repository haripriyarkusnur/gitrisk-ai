"""LangGraph investigation workflow (FR-006).

change -> impact -> incidents -> risk -> gaps -> tests -> draft -> validate -> assemble
                                                            ^________| bounded retries, then a template

The LLM only drafts prose over an evidence catalog. Components, incidents, tests and the risk level are
copied from upstream modules by `assemble`, so a bad draft cannot alter them.
"""

from __future__ import annotations

import json
import operator
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from ai_engine.agents.llm import LLM, LLMError
from ai_engine.evaluators.comparability import assess
from ai_engine.evaluators.grounding import problems
from ai_engine.schemas import Draft, Evidence, Finding, IncidentMatch, RiskReport, TestRecommendation

PROMPT = (Path(__file__).parents[1] / "prompts" / "investigate.md").read_text(encoding="utf-8")
MAX_ATTEMPTS = 3
MAX_ITEMS = 25  # evidence per category; the full data stays in the stored analysis


class State(TypedDict, total=False):
    # inputs
    title: str
    repository_id: int | None
    changes: dict
    impact: dict
    risk: dict
    limitations: list[str]
    # working data
    evidence: Annotated[list[dict], operator.add]
    incidents: list[dict]
    tests: list[dict]
    gaps: list[str]
    messages: list[dict]
    raw: str | None
    draft: dict | None
    attempts: int
    report: dict


def investigate(
    *, title: str, repository_id: int | None, changes: dict, impact: dict, risk: dict, limitations: list[str],
    find_incidents: Callable[[str], list[dict]], llm: LLM | None,
) -> RiskReport:
    result = _workflow(find_incidents, llm).invoke({
        "title": title, "repository_id": repository_id, "changes": changes, "impact": impact, "risk": risk,
        "limitations": limitations, "evidence": [], "attempts": 0, "messages": [], "draft": None,
    })
    return RiskReport.model_validate(result["report"])


def _workflow(find_incidents, llm):
    graph = StateGraph(State)
    graph.add_node("collect_change", _collect_change)
    graph.add_node("collect_impact", _collect_impact)
    graph.add_node("collect_incidents", lambda s: _collect_incidents(s, find_incidents))
    graph.add_node("review_risk", _review_risk)
    graph.add_node("find_gaps", _find_gaps)
    graph.add_node("recommend_tests", _recommend_tests)
    graph.add_node("write_draft", lambda s: _write_draft(s, llm))
    graph.add_node("validate_draft", _validate_draft)
    graph.add_node("assemble", lambda s: _assemble(s, llm))
    order = ["collect_change", "collect_impact", "collect_incidents", "review_risk", "find_gaps", "recommend_tests"]
    graph.add_edge(START, order[0])
    for a, b in zip(order, order[1:], strict=False):
        graph.add_edge(a, b)
    graph.add_conditional_edges("recommend_tests", lambda s: "write_draft" if llm else "assemble")
    graph.add_edge("write_draft", "validate_draft")
    graph.add_conditional_edges(
        "validate_draft", lambda s: "assemble" if s["draft"] or s["attempts"] >= MAX_ATTEMPTS else "write_draft"
    )
    graph.add_edge("assemble", END)
    return graph.compile()


def _facts(state: State, kind: str, items: list[tuple[str, str]]) -> dict:
    first = len(state["evidence"]) + 1
    return {"evidence": [
        Evidence(id=f"E{first + i}", kind=kind, text=text, provenance=provenance).model_dump()
        for i, (text, provenance) in enumerate(items[:MAX_ITEMS])
    ]}


def _collect_change(state: State) -> dict:
    items = []
    for s in sorted(state["changes"]["symbols"], key=lambda s: s["is_test"]):  # tests last: the list is capped
        detail = "; ".join(
            [f"parameter {p} added" for p in s["params_added"]]
            + [f"parameter {p} removed" for p in s["params_removed"]]
            + s["call_changes"]
        )
        items.append((f"{s['change'].capitalize()} {s['kind']} {s['name']} in {s['file']}" + (f": {detail}" if detail else ""),
                      "observed"))
    for m in state["changes"]["module_changes"]:
        spans = ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in m["lines"])
        items.append((f"Changed module-level code in {m['file']}, line(s) {spans}", "observed"))
    if not items:
        files = state["changes"]["files"]
        items.append((f"No code definition changed. Files in the pull request: {', '.join(f['path'] for f in files[:10])}",
                      "observed"))
    return _facts(state, "change", items)


def _collect_impact(state: State) -> dict:
    items = [
        (f"{b['caller']} still uses {b['removed']}, which this change removes", "observed")
        for b in state["impact"]["broken_callers"]
    ]
    for entry in state["impact"]["impacted"]:
        path = " <- ".join(step["id"] for step in entry["path"])
        items.append((f"{entry['name']} depends on the change: {path}", entry["provenance"]))
    return _facts(state, "dependency", items)


def _collect_incidents(state: State, find_incidents) -> dict:
    changed = {s["file"] for s in state["changes"]["symbols"]} | {m["file"] for m in state["changes"]["module_changes"]}
    if not changed:
        return {"incidents": []}
    changed_components = {f.rpartition(".")[0] for f in changed}
    impacted = {c["name"] for c in state["impact"]["components"]}
    query = " ".join([state["title"], *(e["text"] for e in state["evidence"] if e["kind"] == "change"), *changed_components])
    matches = []
    for incident in find_incidents(query):
        level, reasons = assess(incident, changed_components, impacted, state["repository_id"])
        matches.append(IncidentMatch(
            **{k: incident.get(k) for k in ("incident_id", "title", "component", "root_cause", "resolution", "source_url")},
            is_synthetic=incident["is_synthetic"], similarity=incident["similarity"], comparability=level,
            comparability_reasons=reasons, relevance=" ".join(reasons),
        ).model_dump())
    order = {"strong": 0, "partial": 1, "weak": 2}
    matches.sort(key=lambda m: (order[m["comparability"]], -m["similarity"]))
    facts = [
        (f"{m['incident_id']} ({m['comparability']} match{', simulated record' if m['is_synthetic'] else ''}): "
         f"{m['title']}. Root cause: {m['root_cause'] or 'not recorded'}", "recorded")
        for m in matches
    ]
    return {"incidents": matches, **_facts(state, "incident", facts)}


def _review_risk(state: State) -> dict:
    risk = state["risk"]
    items = [(f"Risk level {risk['level']}, score {risk['score']} from {risk['version']}", "computed")]
    items += [(f"Risk factor: {f['label']} ({f['value']})", "computed") for f in risk["factors"][:5]]
    return _facts(state, "risk", items)


def _find_gaps(state: State) -> dict:
    features, gaps = state["risk"]["features"], []
    if features.get("test_coverage") is None:
        gaps.append("No coverage report covers the changed files, so test coverage did not inform the score.")
    if features.get("historical_failure_rate") is None:
        gaps.append("Too few deployment outcomes are recorded for these components to estimate a past failure rate.")
    if features.get("change_frequency") is None:
        gaps.append("Commit history was unavailable, so change frequency did not inform the score.")
    if any(i["provenance"] == "inferred" for i in state["impact"]["impacted"]):
        gaps.append("Some dependencies were matched by method name only. Confirm them before relying on them.")
    return {"gaps": gaps}


def _recommend_tests(state: State) -> dict:
    tests: list[TestRecommendation] = []
    for t in state["impact"]["tests"]:
        origin = t["path"][0]["id"].split("::")[-1]
        tests.append(TestRecommendation(
            title=f"Run {t['name']}", kind="run_existing", target=t["id"], provenance=t["provenance"],
            reason=f"It reaches {origin} in {t['distance']} step(s).",
        ))
    changed_tests = sorted({s["file"] for s in state["changes"]["symbols"] if s["is_test"] and s["change"] != "removed"})
    for file in changed_tests[:5]:
        tests.append(TestRecommendation(
            title=f"Run {file}", kind="run_existing", target=file, provenance="observed",
            reason="This pull request changes tests in this file.",
        ))
    for target in state["impact"]["untested"]:
        file, name = target.split("::", 1)
        tests.append(TestRecommendation(
            title=f"Check test coverage of {name}", kind="check_coverage", target=target, provenance="inferred",
            reason=f"Static analysis found no test that reaches this code in {file}. Tests that reach it dynamically are not visible.",
        ))
    covered = {step["id"].split("::")[0] for t in state["impact"]["tests"] for step in t["path"]}
    for component in state["impact"]["components"]:
        if any(step.get("relation") == "imports" for step in component["via"]):
            continue  # an import alone does not show which behaviour to test
        file = component["via"][-1]["id"]
        file = file.split("::")[0] if "::" in file else file
        if file not in covered and not file.startswith("endpoint:"):
            tests.append(TestRecommendation(
                title=f"Check integration coverage of {component['name']}", kind="check_coverage", target=file,
                provenance="inferred",
                reason="It depends on the change, and static analysis found no test that exercises that path.",
            ))
    facts = [(f"{t.title}: {t.reason}", t.provenance) for t in tests]
    return {"tests": [t.model_dump() for t in tests[:MAX_ITEMS]], **_facts(state, "test", facts)}


def _llm_input(state: State) -> dict:
    return {
        "pull_request_title": state["title"],
        "risk": {k: state["risk"][k] for k in ("level", "score", "version")},
        "evidence": state["evidence"],
        "incidents": [
            {k: m[k] for k in ("incident_id", "title", "component", "root_cause", "comparability", "comparability_reasons")}
            for m in state["incidents"]
        ],
        "missing_evidence": state["gaps"],
    }


def _write_draft(state: State, llm: LLM) -> dict:
    messages = state["messages"] or [{"role": "user", "content": json.dumps(_llm_input(state), ensure_ascii=False)}]
    try:
        raw = llm.complete(PROMPT, messages)
    except LLMError:
        raw = None
    return {"raw": raw, "messages": messages, "attempts": state["attempts"] + 1}


def _validate_draft(state: State) -> dict:
    raw = state["raw"]
    if raw is None:  # the provider failed; retry the same request
        return {"draft": None}
    try:
        draft = Draft.model_validate_json(raw)
        errors = problems(draft, _llm_input(state))
    except ValidationError as exc:
        errors = [f"{'.'.join(map(str, e['loc'])) or 'reply'}: {e['msg']}" for e in exc.errors()[:5]]
    if not errors:
        return {"draft": draft.model_dump()}
    correction = "Your reply was rejected. Fix these problems and send the full JSON object again:\n- " + "\n- ".join(errors[:10])
    return {"draft": None, "messages": [
        *state["messages"], {"role": "assistant", "content": raw[:8000]}, {"role": "user", "content": correction},
    ]}


def _assemble(state: State, llm: LLM | None) -> dict:
    draft = Draft.model_validate(state["draft"]) if state["draft"] else _template(state)
    notes = {n.incident_id: n.relevance for n in draft.incident_notes}
    incidents = [{**m, "relevance": notes.get(m["incident_id"], m["relevance"])} for m in state["incidents"]]
    limitations = list(state["limitations"])
    if llm and not state["draft"]:
        limitations.append("The AI draft was unavailable or failed validation, so this text comes from a fixed template.")
    limitations.append("Production traffic and runtime behaviour cannot be verified before deployment.")
    return {"report": RiskReport(
        summary=draft.summary, risk_level=state["risk"]["level"], risk_score=state["risk"]["score"],
        findings=draft.findings, impacted_components=[c["name"] for c in state["impact"]["components"]],
        historical_incidents=incidents, recommended_tests=state["tests"], evidence=state["evidence"],
        missing_evidence=state["gaps"], limitations=limitations,
        written_by=llm.name if llm and state["draft"] else "template", draft_attempts=state["attempts"],
    ).model_dump()}


def _template(state: State) -> Draft:
    by_kind: dict[str, list[dict]] = {}
    for item in state["evidence"]:
        by_kind.setdefault(item["kind"], []).append(item)
    changes, impact, level = state["changes"], state["impact"], state["risk"]["level"]
    names = [s["name"] for s in changes["symbols"] if not s["is_test"]]
    names += [f"module-level code in {m['file']}" for m in changes["module_changes"]]
    components = impact["components"]

    if names:
        shown = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        summary = f"This pull request changes {shown}. "
        summary += f"{len(components)} other component(s) depend on it." if components else "No other component is known to depend on it."
    else:
        summary = "This pull request changes no analyzed code definition."
    findings = []
    for broken in impact["broken_callers"][:3]:
        cited = next(e["id"] for e in by_kind["dependency"] if broken["caller"] in e["text"])
        findings.append(Finding(statement=f"{broken['caller']} still uses code this change removes.", evidence=[cited]))
    if components:
        listed = ", ".join(c["name"] for c in components[:4])
        findings.append(Finding(statement=f"Affected components: {listed}.", evidence=[e["id"] for e in by_kind["dependency"][:4]]))
    factors = state["risk"]["factors"]
    if level == "LOW":
        reasons = []
        if not components:
            reasons.append("no dependent component was found")
        if not any(f["feature"] == "criticality" for f in factors):
            reasons.append("no critical component is affected")
        if not any(f["feature"] in {"lines_changed", "files_changed"} and f["contribution"] > 0.1 for f in factors):
            reasons.append("the change is small")
        why = ", ".join(reasons) or "the combined risk factors stay below the medium threshold"
        text = f"The risk is low because {why}."
    else:
        text = f"The main risk factors are: {'; '.join(f['label'].lower() for f in factors[:3])}."
    findings.append(Finding(statement=text, evidence=[e["id"] for e in by_kind["risk"][:4]]))
    for match, item in list(zip(state["incidents"], by_kind.get("incident", []), strict=False))[:2]:
        if match["comparability"] != "weak":
            statement = f"Similar past incident {match['incident_id']}: {match['title']}"
            findings.append(Finding(statement=statement[:400], evidence=[item["id"]]))
    return Draft(summary=summary[:700], findings=[f.model_copy(update={"statement": f.statement[:400]}) for f in findings])
