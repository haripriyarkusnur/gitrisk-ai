"""Every tenant-owned row carries org_id, and every read filters on it."""

from __future__ import annotations

from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    and_,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from ai_engine.embeddings import DIMENSIONS

Json = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


def now() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator):
    """SQLite drops time zones; put UTC back on the way out."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UtcDateTime, dict: Json, list: Json}


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))  # admin | tech_lead | developer | qa | devops
    password_hash: Mapped[str] = mapped_column(String(200))
    organization: Mapped[Organization] = relationship(lazy="joined")


class Installation(Base):
    """A GitHub App installation, claimed by exactly one organization."""

    __tablename__ = "installations"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)  # GitHub's id
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    account: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(default=now)


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("org_id", "github_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    installation_id: Mapped[int | None] = mapped_column(ForeignKey("installations.id", ondelete="SET NULL"), index=True)
    github_id: Mapped[int | None] = mapped_column(BigInteger)
    full_name: Mapped[str] = mapped_column(String(300))
    active: Mapped[bool] = mapped_column(default=True)
    restricted: Mapped[bool] = mapped_column(default=False)  # visible only to admins and granted users
    is_demo: Mapped[bool] = mapped_column(default=False)
    critical_paths: Mapped[dict] = mapped_column(default=dict)  # component glob -> 0..1
    post_comment: Mapped[bool] = mapped_column(default=False)
    coverage_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)

    @hybrid_property
    def is_public_link(self) -> bool:
        """Added by pasting a link, not through the GitHub App. It is read anonymously and never written to."""
        return self.github_id is None and not self.is_demo

    @is_public_link.inplace.expression
    @classmethod
    def _is_public_link(cls):
        return and_(cls.github_id.is_(None), cls.is_demo.is_(False))


class RepositoryGrant(Base):
    __tablename__ = "repository_grants"
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)


class PullRequest(Base):
    __tablename__ = "pull_requests"
    __table_args__ = (UniqueConstraint("repository_id", "number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    number: Mapped[int]
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(200))
    branch: Mapped[str] = mapped_column(String(300))
    base_branch: Mapped[str] = mapped_column(String(300))
    head_sha: Mapped[str] = mapped_column(String(64))
    base_sha: Mapped[str] = mapped_column(String(64))
    url: Mapped[str | None] = mapped_column(String(500))
    comment_id: Mapped[int | None] = mapped_column(BigInteger)
    github_updated_at: Mapped[datetime] = mapped_column(default=now)
    created_at: Mapped[datetime] = mapped_column(default=now)
    repository: Mapped[Repository] = relationship(lazy="joined")


class Analysis(Base):
    """One analysis of one commit. Reports are never overwritten by a later commit."""

    __tablename__ = "analyses"
    __table_args__ = (
        UniqueConstraint("pull_request_id", "head_sha", "run", name="uq_analysis_commit_run"),
        Index("ix_analyses_org_created", "org_id", "created_at"),
        Index("ix_analyses_status", "status", "updated_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    pull_request_id: Mapped[int] = mapped_column(ForeignKey("pull_requests.id", ondelete="CASCADE"))
    head_sha: Mapped[str] = mapped_column(String(64))
    base_sha: Mapped[str] = mapped_column(String(64))
    run: Mapped[int] = mapped_column(default=0)  # 0 for the webhook, then 1, 2... for manual re-runs
    trigger: Mapped[str] = mapped_column(String(40))
    triggered_by: Mapped[str] = mapped_column(String(320))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|retrying|completed|failed|superseded
    stage: Mapped[str | None] = mapped_column(String(20))  # reading|mapping|scoring|writing|publishing, the latest step begun
    attempts: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(Text)
    risk_level: Mapped[str | None] = mapped_column(String(10))
    risk_score: Mapped[float | None]
    scorer_version: Mapped[str | None] = mapped_column(String(120))
    features: Mapped[dict | None]
    changes: Mapped[dict | None]
    impact: Mapped[dict | None]
    risk: Mapped[dict | None]
    report: Mapped[dict | None]
    check_run_id: Mapped[int | None] = mapped_column(BigInteger)
    published_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    pull_request: Mapped[PullRequest] = relationship(lazy="joined")


class WebhookDelivery(Base):
    __tablename__ = "webhook_deliveries"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)  # X-GitHub-Delivery
    event: Mapped[str] = mapped_column(String(60))
    received_at: Mapped[datetime] = mapped_column(default=now)


class GraphSnapshot(Base):
    """Dependency graph at one commit, used when GRAPH_BACKEND=sql."""

    __tablename__ = "graph_snapshots"
    __table_args__ = (UniqueConstraint("repository_id", "commit_sha"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    commit_sha: Mapped[str] = mapped_column(String(64))
    data: Mapped[dict]


class CoverageReport(Base):
    __tablename__ = "coverage_reports"
    __table_args__ = (UniqueConstraint("repository_id", "commit_sha"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    commit_sha: Mapped[str] = mapped_column(String(64))
    files: Mapped[dict]  # path -> [covered lines, measurable lines]
    created_at: Mapped[datetime] = mapped_column(default=now)


class Deployment(Base):
    """What happened after release. These rows are the only source of observed training labels."""

    __tablename__ = "deployments"
    __table_args__ = (Index("ix_deployments_repo_time", "repository_id", "deployed_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    pull_request_id: Mapped[int | None] = mapped_column(ForeignKey("pull_requests.id", ondelete="SET NULL"))
    commit_sha: Mapped[str] = mapped_column(String(64))
    components: Mapped[list] = mapped_column(default=list)
    deployed_at: Mapped[datetime]
    regressed_at: Mapped[datetime | None]  # start of the linked incident or rollback
    is_synthetic: Mapped[bool] = mapped_column(default=False)


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (UniqueConstraint("org_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    repository_id: Mapped[int | None] = mapped_column(ForeignKey("repositories.id", ondelete="SET NULL"))
    deployment_id: Mapped[int | None] = mapped_column(ForeignKey("deployments.id", ondelete="SET NULL"))
    key: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    component: Mapped[str | None] = mapped_column(String(300))
    incident_type: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(10))
    language: Mapped[str | None] = mapped_column(String(30))
    root_cause: Mapped[str | None] = mapped_column(Text)
    resolution: Mapped[str | None] = mapped_column(Text)
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    related_pull_requests: Mapped[list] = mapped_column(default=list)
    source_url: Mapped[str | None] = mapped_column(String(500))
    occurred_at: Mapped[datetime]
    is_synthetic: Mapped[bool] = mapped_column(default=False)
    embedder: Mapped[str] = mapped_column(String(120))
    embedding: Mapped[list] = mapped_column(Vector(DIMENSIONS).with_variant(JSON(), "sqlite"))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    actor: Mapped[str] = mapped_column(String(320))
    action: Mapped[str] = mapped_column(String(80))
    detail: Mapped[dict] = mapped_column(default=dict)
    created_at: Mapped[datetime] = mapped_column(default=now)


class ServerSecret(Base):
    """Belongs to the server, not to one organization. Encrypted with a key made from SECRET_KEY."""

    __tablename__ = "server_secrets"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    encrypted: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
