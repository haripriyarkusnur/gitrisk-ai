from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- what the LLM may write: prose that cites evidence ids ---


class Finding(Strict):
    statement: str = Field(min_length=1, max_length=400)
    evidence: list[str] = Field(min_length=1, max_length=8)


class IncidentNote(Strict):
    incident_id: str
    relevance: str = Field(min_length=1, max_length=400)


class Draft(Strict):
    summary: str = Field(min_length=1, max_length=700)
    findings: list[Finding] = Field(min_length=1, max_length=8)
    incident_notes: list[IncidentNote] = Field(default_factory=list, max_length=5)


# --- the report: everything except prose is assembled by code ---


class Evidence(BaseModel):
    id: str
    kind: Literal["change", "dependency", "incident", "risk", "test", "limitation"]
    text: str
    provenance: Literal["observed", "inferred", "computed", "recorded"]


class IncidentMatch(BaseModel):
    incident_id: str
    title: str
    component: str | None = None
    root_cause: str | None = None
    resolution: str | None = None
    source_url: str | None = None
    is_synthetic: bool = False
    similarity: float
    comparability: Literal["strong", "partial", "weak"]
    comparability_reasons: list[str]
    relevance: str


class TestRecommendation(BaseModel):
    __test__ = False
    title: str
    kind: Literal["run_existing", "check_coverage"]
    target: str
    reason: str
    provenance: Literal["observed", "inferred"]


class RiskReport(BaseModel):
    summary: str
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    risk_score: float
    findings: list[Finding]
    impacted_components: list[str]
    historical_incidents: list[IncidentMatch]
    recommended_tests: list[TestRecommendation]
    evidence: list[Evidence]
    missing_evidence: list[str]
    limitations: list[str]
    written_by: str  # "template" or "<provider>:<model>"
    draft_attempts: int = 0
