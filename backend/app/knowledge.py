"""Workspace-scoped application knowledge primitives.

All records are derived from observed browser evidence. This module never visits a
user-supplied URL; it stores and serves observations produced by trusted TestFlow flows.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.tables import Base, WorkspaceOwned, utcnow


def normalize_page_url(value: str) -> str:
    """Normalize a same-origin page URL without dropping its route path."""
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("A valid HTTP(S) URL without embedded credentials is required")
    host = parsed.hostname.lower()
    if parsed.port:
        host = f"{host}:{parsed.port}"
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((parsed.scheme.lower(), host, path, "", ""))


def normalize_origin(value: str) -> str:
    normalized = normalize_page_url(value)
    parsed = urlsplit(normalized)
    original = urlsplit(value.strip())
    if original.path not in ("", "/") or original.query or original.fragment:
        raise ValueError("Application origin must not contain a path, query or fragment")
    return f"{parsed.scheme}://{parsed.netloc}"


def stable_fingerprint(value: dict) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def element_identity(element: dict) -> str:
    identity = "|".join(str(element.get(k, "")).strip().lower() for k in ("role", "name", "tag", "href"))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]


class ApplicationRow(WorkspaceOwned, Base):
    __tablename__ = "known_applications"
    __table_args__ = (UniqueConstraint("workspace_id", "origin", name="uq_known_app_workspace_origin"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    origin: Mapped[str] = mapped_column(String(512), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ApplicationPageRow(WorkspaceOwned, Base):
    __tablename__ = "known_application_pages"
    __table_args__ = (UniqueConstraint("workspace_id", "application_id", "page_url", name="uq_known_page"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("known_applications.id", ondelete="CASCADE"), index=True)
    page_url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(300), default="")
    headings: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str] = mapped_column(Text, default="")
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    stale: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    last_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    observation_count: Mapped[int] = mapped_column(Integer, default=0)


class ApplicationObservationRow(WorkspaceOwned, Base):
    """Append-only evidence record for a page observation."""
    __tablename__ = "known_application_observations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("known_applications.id", ondelete="CASCADE"), index=True)
    page_id: Mapped[str] = mapped_column(ForeignKey("known_application_pages.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(24))
    source_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    confidence: Mapped[float] = mapped_column(Float)
    evidence: Mapped[dict] = mapped_column(JSON)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ApplicationElementRow(WorkspaceOwned, Base):
    __tablename__ = "known_application_elements"
    __table_args__ = (UniqueConstraint("workspace_id", "page_id", "element_key", name="uq_known_element"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    page_id: Mapped[str] = mapped_column(ForeignKey("known_application_pages.id", ondelete="CASCADE"), index=True)
    element_key: Mapped[str] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(String(40), default="")
    name: Mapped[str] = mapped_column(String(240), default="")
    tag: Mapped[str] = mapped_column(String(32), default="")
    selector_hint: Mapped[str] = mapped_column(String(500), default="")
    href: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApplicationNavigationRow(WorkspaceOwned, Base):
    __tablename__ = "known_application_navigation"
    __table_args__ = (UniqueConstraint("workspace_id", "application_id", "source_page_url", "target_page_url", "label", name="uq_known_navigation"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("known_applications.id", ondelete="CASCADE"), index=True)
    source_page_url: Mapped[str] = mapped_column(Text)
    target_page_url: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(String(240), default="")
    observed_count: Mapped[int] = mapped_column(Integer, default=1)
    last_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApplicationWorkflowRow(WorkspaceOwned, Base):
    __tablename__ = "known_application_workflows"
    __table_args__ = (UniqueConstraint("workspace_id", "application_id", "workflow_id", name="uq_known_workflow_binding"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    application_id: Mapped[str] = mapped_column(ForeignKey("known_applications.id", ondelete="CASCADE"), index=True)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("learned_workflows.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
