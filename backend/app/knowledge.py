"""Workspace-scoped application knowledge primitives.

All records are derived from observed browser evidence. This module never visits a
user-supplied URL; it stores and serves observations produced by trusted TestFlow flows.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column

from app.db.tables import Base, WorkspaceOwned, RunRow, utcnow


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
    parsed = urlsplit(normalize_page_url(value))
    return f"{parsed.scheme}://{parsed.netloc}"


def normalize_application_origin(value: str) -> str:
    normalized = normalize_page_url(value)
    parsed = urlsplit(normalized)
    original = urlsplit(value.strip())
    if original.path not in ("", "/") or original.query or original.fragment:
        raise ValueError("Application origin must not contain a path, query or fragment")
    return f"{parsed.scheme}://{parsed.netloc}"


def safe_same_origin_href(base_url: str, href: str) -> str:
    if not href:
        return ""
    try:
        target = normalize_page_url(urljoin(base_url, href))
        return target if normalize_origin(target) == normalize_origin(base_url) else ""
    except ValueError:
        return ""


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


async def capture_run_observation(sessions, run_id: str, payload: dict) -> None:
    """Persist a structured Playwright observation under the owning run workspace."""
    import uuid
    import re
    from urllib.parse import urljoin
    from datetime import UTC, datetime

    try:
        page_url = normalize_page_url(str(payload.get("page_url", "")))
        title = str(payload.get("title", ""))[:300]
        summary = str(payload.get("summary", ""))[:4000]
        headings = [str(x)[:300] for x in payload.get("headings", [])[:100] if isinstance(x, str)]
        elements = payload.get("elements", [])[:300]
        links = payload.get("links", [])[:200]
        email_pattern = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
        phone_pattern = re.compile(r"(?<!\w)\+?\d[\d .()-]{7,}\d(?!\w)")
        def safe_text(value: str) -> str:
            return phone_pattern.sub("[redacted]", email_pattern.sub("[redacted]", value))
        title, summary = safe_text(title), safe_text(summary)
        headings = [safe_text(x) for x in headings]
    except (ValueError, TypeError):
        return

    async with sessions() as db:
        run = (await db.execute(select(RunRow).where(RunRow.id == run_id))).scalar_one_or_none()
        if run is None or normalize_origin(run.url) != normalize_origin(page_url):
            return
        origin = normalize_origin(run.url)
        workspace_id = run.workspace_id or "legacy"
        app = (await db.execute(select(ApplicationRow).where(ApplicationRow.origin == origin))).scalar_one_or_none()
        if app is None:
            app = ApplicationRow(id=uuid.uuid4().hex, workspace_id=workspace_id,
                name=urlsplit(origin).hostname or origin, origin=origin)
            db.add(app)
            await db.flush()
        clean_elements = []
        for item in elements:
            if not isinstance(item, dict):
                continue
            name = safe_text(str(item.get("name", ""))[:240])
            clean_elements.append({
                "role": str(item.get("role", ""))[:40],
                "name": name,
                "tag": str(item.get("tag", ""))[:32],
                "selector_hint": str(item.get("selector_hint", ""))[:500],
                "href": safe_same_origin_href(page_url, str(item.get("href", ""))),
            })
        clean_links = []
        for item in links:
            if not isinstance(item, dict):
                continue
            try:
                target = normalize_page_url(urljoin(page_url, str(item.get("url", ""))))
            except ValueError:
                continue
            if normalize_origin(target) == origin:
                clean_links.append({"url": target, "label": safe_text(str(item.get("label", ""))[:240])})
        evidence = {"title": title, "headings": headings, "summary": summary,
                    "elements": clean_elements, "links": clean_links}
        fingerprint = stable_fingerprint(evidence)
        now = datetime.now(UTC)
        page = (await db.execute(select(ApplicationPageRow).where(
            ApplicationPageRow.application_id == app.id, ApplicationPageRow.page_url == page_url
        ))).scalar_one_or_none()
        if page is None:
            page = ApplicationPageRow(id=uuid.uuid4().hex, workspace_id=workspace_id,
                application_id=app.id, page_url=page_url, title=title, headings=headings,
                summary=summary, fingerprint=fingerprint, stale=False,
                last_observed_at=now, observation_count=1)
            db.add(page)
            await db.flush()
        else:
            page.title, page.headings, page.summary = title, headings, summary
            page.fingerprint, page.stale = fingerprint, False
            page.last_observed_at, page.observation_count = now, page.observation_count + 1
        db.add(ApplicationObservationRow(id=uuid.uuid4().hex, workspace_id=workspace_id,
            application_id=app.id, page_id=page.id, source="run", source_ref=run_id,
            fingerprint=fingerprint, confidence=CONFIDENCE_RUN, evidence=evidence, observed_at=now))
        keys = set()
        for item in clean_elements:
            key = element_identity(item)
            keys.add(key)
            row = (await db.execute(select(ApplicationElementRow).where(
                ApplicationElementRow.page_id == page.id, ApplicationElementRow.element_key == key
            ))).scalar_one_or_none()
            if row is None:
                db.add(ApplicationElementRow(id=uuid.uuid4().hex, workspace_id=workspace_id,
                    page_id=page.id, element_key=key, **item, active=True,
                    first_seen_at=now, last_seen_at=now))
            else:
                for field, value in item.items():
                    setattr(row, field, value)
                row.active, row.last_seen_at = True, now
        existing = (await db.execute(select(ApplicationElementRow).where(
            ApplicationElementRow.page_id == page.id))).scalars().all()
        for row in existing:
            if row.element_key not in keys:
                row.active = False
        for item in clean_links:
            edge = (await db.execute(select(ApplicationNavigationRow).where(
                ApplicationNavigationRow.application_id == app.id,
                ApplicationNavigationRow.source_page_url == page_url,
                ApplicationNavigationRow.target_page_url == item["url"],
                ApplicationNavigationRow.label == item["label"]
            ))).scalar_one_or_none()
            if edge is None:
                db.add(ApplicationNavigationRow(id=uuid.uuid4().hex, workspace_id=workspace_id,
                    application_id=app.id, source_page_url=page_url, target_page_url=item["url"],
                    label=item["label"], observed_count=1, last_observed_at=now))
            else:
                edge.observed_count += 1
                edge.last_observed_at = now
        await db.commit()


CONFIDENCE_RUN = 0.95
