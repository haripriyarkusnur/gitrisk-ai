from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl

Role = Literal["admin", "tech_lead", "developer", "qa", "devops"]
Weight = Annotated[float, Field(ge=0, le=1)]


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


class SignupIn(BaseModel):
    organization: str = Field(max_length=200, pattern=r"\S")
    name: str = Field(max_length=200, pattern=r"\S")
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    password: str = Field(min_length=12, max_length=200)


class PullRequestLinkIn(BaseModel):
    url: str = Field(max_length=500)


class UserIn(BaseModel):
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str = Field(min_length=1, max_length=200)
    role: Role
    password: str = Field(min_length=12, max_length=200)


class UserEdit(BaseModel):
    """Only the fields that are sent change."""

    email: str | None = Field(None, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    name: str | None = Field(None, max_length=200, pattern=r"\S")
    role: Role | None = None
    password: str | None = Field(None, min_length=12, max_length=200)


class GitHubAppIn(BaseModel):
    app_id: str = Field(pattern=r"^\s*\d{1,20}\s*$")
    client_secret: str = Field(min_length=10, max_length=200)
    private_key: str = Field(min_length=100, max_length=20_000)
    webhook_secret: str = Field("", max_length=200)


class RepositoryIn(BaseModel):
    critical_paths: dict[str, Weight] | None = None
    post_comment: bool | None = None
    restricted: bool | None = None
    granted_user_ids: list[int] | None = None


class DeploymentIn(BaseModel):
    repository_id: int
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    pull_request_number: int | None = None
    components: list[str] = Field(default_factory=list, max_length=500)
    deployed_at: AwareDatetime


class IncidentIn(BaseModel):
    key: str = Field(min_length=1, max_length=60, pattern=r"^[\w.-]+$")
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=20_000)
    repository_id: int | None = None
    deployment_id: int | None = Field(None, description="The deployment that caused this incident")
    component: str | None = Field(None, max_length=300)
    incident_type: str = Field(max_length=60)
    severity: Literal["SEV1", "SEV2", "SEV3", "SEV4"]
    language: Literal["python", "typescript"] | None = None
    root_cause: str | None = Field(None, max_length=20_000)
    resolution: str | None = Field(None, max_length=20_000)
    commit_sha: str | None = Field(None, max_length=64)
    related_pull_requests: list[int] = Field(default_factory=list, max_length=50)
    source_url: HttpUrl | None = None
    occurred_at: AwareDatetime


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: Role
    organization: str


class HealthOut(BaseModel):
    status: str
    database: str
    time: datetime
