"""PostgreSQL schema (portable to SQLite for local development).

JSON columns use JSONB on PostgreSQL. Large metric/event streams live in
simulation_metrics / simulation_events and can later move to a time-series store.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def _id() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str | None] = mapped_column(String(300), nullable=True)
    authentication_provider: Mapped[str] = mapped_column(String(50), default="password")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    visibility: Mapped[str] = mapped_column(String(20), default="private")
    settings_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20), default="viewer")  # owner | editor | viewer


class ArchitectureRow(Base):
    __tablename__ = "architectures"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    active_version_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ArchitectureVersion(Base):
    __tablename__ = "architecture_versions"
    __table_args__ = (UniqueConstraint("architecture_id", "version_number"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    architecture_id: Mapped[str] = mapped_column(ForeignKey("architectures.id", ondelete="CASCADE"), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    graph_json: Mapped[dict] = mapped_column(JSONType)
    schema_version: Mapped[str] = mapped_column(String(20), default="1.0")
    label: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    parent_version_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ComponentCatalogRow(Base):
    __tablename__ = "component_catalog"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    component_type: Mapped[str] = mapped_column(String(100), unique=True)
    schema_version: Mapped[str] = mapped_column(String(20))
    configuration_schema: Mapped[dict] = mapped_column(JSONType)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONType)
    plugin_version: Mapped[str] = mapped_column(String(20))


class Workload(Base):
    __tablename__ = "workloads"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    config_json: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SimulationRun(Base):
    __tablename__ = "simulation_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    architecture_version_id: Mapped[str] = mapped_column(ForeignKey("architecture_versions.id"), index=True)
    name: Mapped[str] = mapped_column(String(300), default="")
    execution_mode: Mapped[str] = mapped_column(String(20), default="simulated")
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    engine_version: Mapped[str] = mapped_column(String(20))
    configuration_json: Mapped[dict] = mapped_column(JSONType)
    random_seed: Mapped[int] = mapped_column(Integer)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SimulationMetric(Base):
    __tablename__ = "simulation_metrics"
    __table_args__ = (Index("ix_metrics_run_comp_name", "simulation_run_id", "component_id", "metric_name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_run_id: Mapped[str] = mapped_column(ForeignKey("simulation_runs.id", ondelete="CASCADE"))
    component_id: Mapped[str] = mapped_column(String(128))
    metric_name: Mapped[str] = mapped_column(String(64))
    metric_value: Mapped[float] = mapped_column(Float)
    timestamp: Mapped[float] = mapped_column(Float)
    aggregation_window: Mapped[float] = mapped_column(Float)


class SimulationEvent(Base):
    __tablename__ = "simulation_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_run_id: Mapped[str] = mapped_column(ForeignKey("simulation_runs.id", ondelete="CASCADE"), index=True)
    component_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64))
    event_timestamp: Mapped[float] = mapped_column(Float)
    event_payload: Mapped[dict] = mapped_column(JSONType, default=dict)


class SimulationResult(Base):
    __tablename__ = "simulation_results"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    simulation_run_id: Mapped[str] = mapped_column(ForeignKey("simulation_runs.id", ondelete="CASCADE"), unique=True)
    summary_json: Mapped[dict] = mapped_column(JSONType)
    bottlenecks_json: Mapped[list] = mapped_column(JSONType)
    cost_summary_json: Mapped[dict] = mapped_column(JSONType)
    full_result_json: Mapped[dict] = mapped_column(JSONType)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AssistantConversation(Base):
    __tablename__ = "assistant_conversations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    context_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    messages = relationship("AssistantMessage", order_by="AssistantMessage.seq", cascade="all, delete-orphan")


class AssistantMessage(Base):
    __tablename__ = "assistant_messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("assistant_conversations.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text, default="")
    tool_calls_json: Mapped[list] = mapped_column(JSONType, default=list)
    api_content_json: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Recommendation(Base):
    __tablename__ = "recommendations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    simulation_run_id: Mapped[str] = mapped_column(ForeignKey("simulation_runs.id", ondelete="CASCADE"), index=True)
    recommendation_type: Mapped[str] = mapped_column(String(50))
    explanation: Mapped[str] = mapped_column(Text)
    evidence_json: Mapped[dict] = mapped_column(JSONType)
    proposed_changes_json: Mapped[list] = mapped_column(JSONType)
    details_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    confidence: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="proposed")  # proposed | applied | dismissed
    applied_version_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HardwareCatalogRow(Base):
    __tablename__ = "hardware_catalog"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    manufacturer: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(100))
    hardware_type: Mapped[str] = mapped_column(String(50))
    specifications_json: Mapped[dict] = mapped_column(JSONType)
    pricing_json: Mapped[dict] = mapped_column(JSONType)
    source: Mapped[str] = mapped_column(String(300))
    version: Mapped[str] = mapped_column(String(50))


class CloudPricing(Base):
    __tablename__ = "cloud_pricing"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    provider: Mapped[str] = mapped_column(String(100))
    region: Mapped[str] = mapped_column(String(100))
    instance_type: Mapped[str] = mapped_column(String(100))
    price_per_hour: Mapped[float] = mapped_column(Float)
    effective_date: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(300))


class EnergyPricing(Base):
    __tablename__ = "energy_pricing"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    region: Mapped[str] = mapped_column(String(100))
    electricity_price_per_kwh: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    effective_date: Mapped[str] = mapped_column(String(20))


class ChallengeAttempt(Base):
    __tablename__ = "challenge_attempts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    challenge_id: Mapped[str] = mapped_column(String(100), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    simulation_run_id: Mapped[str] = mapped_column(ForeignKey("simulation_runs.id", ondelete="CASCADE"))
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    results_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
