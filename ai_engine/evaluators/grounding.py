"""Reject drafts that cite or name anything absent from the facts."""

from __future__ import annotations

import json
import re

from ai_engine.schemas import Draft

# Things that look like identifiers, paths, incident keys, calls or measured numbers.
NAMED = re.compile(
    r"`([^`]+)`|\b([A-Za-z]+-\d+)\b|\b(\w+(?:[/_]\w+)+(?:\.\w+)?)\b|\b(\w+)\(\)|(\d+(?:\.\d+)?%?)|\b([a-z]+[A-Z]\w*)\b"
)


def problems(draft: Draft, facts: dict) -> list[str]:
    ids = {e["id"] for e in facts["evidence"]}
    incidents = {i["incident_id"] for i in facts["incidents"]}
    known = json.dumps(facts, ensure_ascii=False).lower()
    numbers = set(re.findall(r"\d+(?:\.\d+)?", known))
    found = []
    for finding in draft.findings:
        for cited in finding.evidence:
            if cited not in ids:
                found.append(f"evidence id {cited} does not exist")
    for note in draft.incident_notes:
        if note.incident_id not in incidents:
            found.append(f"incident {note.incident_id} does not exist")
    prose = [draft.summary, *(f.statement for f in draft.findings), *(n.relevance for n in draft.incident_notes)]
    for text in prose:
        for match in NAMED.finditer(text):
            name = next(g for g in match.groups() if g).strip("()").lower()
            if match.group(5):
                value = name.rstrip("%")
                as_fraction = f"{float(value) / 100:g}" if name.endswith("%") else value
                if value not in numbers and as_fraction not in numbers:
                    found.append(f"number {name} is not in the evidence")
            elif name not in known and name not in ids:
                found.append(f"'{name}' is not in the evidence")
    return sorted(set(found))
