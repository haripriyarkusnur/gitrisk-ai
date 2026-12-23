"""Judge whether a retrieved incident is really comparable, with stated reasons."""

from __future__ import annotations


def assess(incident: dict, changed: set[str], impacted: set[str], repository_id: int | None) -> tuple[str, list[str]]:
    component, reasons, points = incident.get("component"), [], 0
    if component and component in changed:
        points += 2
        reasons.append(f"It affected {component}, which this pull request changes.")
    elif component and component in impacted:
        points += 1
        reasons.append(f"It affected {component}, which depends on the changed code.")
    elif component:
        reasons.append(f"It affected {component}, which this change is not known to reach.")
    if repository_id is not None and incident.get("repository_id") == repository_id:
        points += 1
        reasons.append("It happened in the same repository.")
    else:
        reasons.append("It happened in a different repository, or its repository was not recorded.")
    if incident["similarity"] >= 0.35:
        points += 1
        reasons.append("Its description closely matches the change.")
    level = "strong" if points >= 3 else "partial" if points == 2 else "weak"
    return level, reasons
