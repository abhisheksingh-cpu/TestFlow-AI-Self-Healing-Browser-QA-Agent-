"""Application Knowledge Layer API: registration, evidence ingestion and reuse."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urljoin, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.auth import require_api_key
from app.db.tables import WorkflowRow, RunRow, ExplorationRow
from app.knowledge import (
    ApplicationElementRow, ApplicationNavigationRow, ApplicationObservationRow,
    ApplicationPageRow, ApplicationRow, ApplicationWorkflowRow,
    element_identity, normalize_application_origin, normalize_origin, normalize_page_url, safe_same_origin_href, stable_fingerprint,
)

router = APIRouter(prefix="/api/knowledge", tags=["application knowledge"], dependencies=[Depends(require_api_key)])
SOURCES = {"run", "exploration", "recording", "manual"}
CONFIDENCE = {"run": 0.95, "exploration": 0.85, "recording": 0.9, "manual": 0.5}


class RegisterApplicationRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120, description="Human-readable application name")
    origin: str = Field(..., max_length=2048, description="Application origin, for example https://playwright.dev")


class KnowledgeElementInput(BaseModel):
    role: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=240)
    tag: str = Field(default="", max_length=32)
    selector_hint: str = Field(default="", max_length=500)
    href: str = Field(default="", max_length=2048)


class KnowledgeLinkInput(BaseModel):
    url: str = Field(..., max_length=2048)
    label: str = Field(default="", max_length=240)


class IngestObservationRequest(BaseModel):
    source: str = Field(default="manual", description="Observation provenance: manual, run, exploration or recording")
    source_ref: str = Field(default="", max_length=64)
    page_url: str = Field(..., max_length=2048)
    title: str = Field(default="", max_length=300)
    summary: str = Field(default="", max_length=4000)
    headings: list[str] = Field(default_factory=list, max_length=100)
    elements: list[KnowledgeElementInput] = Field(default_factory=list, max_length=300)
    links: list[KnowledgeLinkInput] = Field(default_factory=list, max_length=200)


def _bounded_text(value, limit: int, field: str) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise HTTPException(422, f"{field} must be text of at most {limit} characters")
    return value.strip()


def _safe_content_text(value: str) -> str:
    import re
    value = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[redacted]", value)
    return re.sub(r"(?<!\w)\+?\d[\d .()-]{7,}\d(?!\w)", "[redacted]", value)


async def _application(db, app_id: str):
    row = (await db.execute(select(ApplicationRow).where(ApplicationRow.id == app_id))).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "Application not found in this workspace")
    return row


@router.post("/applications", status_code=201)
async def register_application(request: Request):
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(422, "Expected an application object")
    try:
        origin = normalize_application_origin(str(body.origin))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    name = _bounded_text(body.name or (urlsplit(origin).hostname or ""), 120, "name")
    if not name:
        raise HTTPException(422, "name cannot be empty")
    async with request.app.state.sessions() as db:
        existing = (await db.execute(select(ApplicationRow).where(ApplicationRow.origin == origin))).scalar_one_or_none()
        if existing:
            return {"id": existing.id, "name": existing.name, "origin": existing.origin, "created": False}
        row = ApplicationRow(id=uuid.uuid4().hex, name=name, origin=origin)
        db.add(row)
        await db.commit()
        return {"id": row.id, "name": row.name, "origin": row.origin, "created": True}


@router.get("/applications")
async def list_applications(request: Request):
    async with request.app.state.sessions() as db:
        rows = (await db.execute(select(ApplicationRow).order_by(ApplicationRow.updated_at.desc()))).scalars().all()
        return [{"id": r.id, "name": r.name, "origin": r.origin, "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat()} for r in rows]


@router.post("/applications/{app_id}/observations", status_code=201)
async def ingest_observation(app_id: str, request: Request):
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(422, "Expected an observation object")
    source = body.get("source", "manual")
    if source not in SOURCES:
        raise HTTPException(422, "source must be run, exploration, recording or manual")
    source_ref = _bounded_text(body.get("source_ref", ""), 64, "source_ref")
    if source != "manual" and not source_ref:
        raise HTTPException(422, "source_ref is required for run, exploration and recording observations")
    try:
        page_url = normalize_page_url(str(body.get("page_url", "")))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    title = _safe_content_text(_bounded_text(body.get("title", ""), 300, "title"))
    summary = _safe_content_text(_bounded_text(body.get("summary", ""), 4000, "summary"))
    headings = body.get("headings", [])
    elements = body.get("elements", [])
    links = body.get("links", [])
    if not isinstance(headings, list) or len(headings) > 100 or any(not isinstance(x, str) or len(x) > 300 for x in headings):
        raise HTTPException(422, "headings must contain at most 100 short strings")
    headings = [_safe_content_text(x) for x in headings]
    if not isinstance(elements, list) or len(elements) > 300:
        raise HTTPException(422, "elements must be an array of at most 300 entries")
    if not isinstance(links, list) or len(links) > 200:
        raise HTTPException(422, "links must be an array of at most 200 entries")
    clean_elements = []
    for item in elements:
        if not isinstance(item, dict):
            raise HTTPException(422, "Each element must be an object")
        clean = {
            "role": _bounded_text(item.get("role", ""), 40, "element.role"),
            "name": _safe_content_text(_bounded_text(item.get("name", ""), 240, "element.name")),
            "tag": _bounded_text(item.get("tag", ""), 32, "element.tag"),
            "selector_hint": _bounded_text(item.get("selector_hint", ""), 500, "element.selector_hint"),
            "href": safe_same_origin_href(page_url, _bounded_text(item.get("href", ""), 2048, "element.href")),
        }
        clean_elements.append(clean)
    clean_links = []
    for item in links:
        if not isinstance(item, dict):
            raise HTTPException(422, "Each link must be an object")
        try:
            target = normalize_page_url(str(item.get("url", "")))
        except ValueError:
            continue
        label = _safe_content_text(_bounded_text(item.get("label", ""), 240, "link.label"))
        clean_links.append({"url": target, "label": label})
    evidence = {"title": title, "headings": headings, "summary": summary, "elements": clean_elements, "links": clean_links}
    fingerprint = stable_fingerprint(evidence)
    async with request.app.state.sessions() as db:
        app = await _application(db, app_id)
        app_origin = app.origin
        if normalize_origin(page_url) != app_origin:
            raise HTTPException(422, "Observed page must belong to the registered application origin")
        if source == "run":
            provenance = (await db.execute(select(RunRow).where(RunRow.id == source_ref))).scalar_one_or_none()
            if provenance is None or normalize_origin(provenance.url) != app.origin:
                raise HTTPException(422, "Run provenance is missing or belongs to another application")
        elif source == "exploration":
            provenance = (await db.execute(select(ExplorationRow).where(ExplorationRow.id == source_ref))).scalar_one_or_none()
            if provenance is None or normalize_origin(provenance.url) != app.origin:
                raise HTTPException(422, "Exploration provenance is missing or belongs to another application")
        elif source == "recording":
            provenance = (await db.execute(select(WorkflowRow).where(WorkflowRow.id == source_ref))).scalar_one_or_none()
            if provenance is None or normalize_origin(provenance.origin) != app.origin:
                raise HTTPException(422, "Recording provenance is missing or belongs to another application")
        page = (await db.execute(select(ApplicationPageRow).where(
            ApplicationPageRow.application_id == app_id, ApplicationPageRow.page_url == page_url
        ))).scalar_one_or_none()
        changed = page is not None and page.fingerprint != fingerprint
        now = datetime.now(UTC)
        if page is None:
            page = ApplicationPageRow(id=uuid.uuid4().hex, application_id=app_id, page_url=page_url,
                title=title, headings=headings, summary=summary, fingerprint=fingerprint,
                stale=False, last_observed_at=now, observation_count=1)
            db.add(page)
            await db.flush()
        else:
            page.title, page.headings, page.summary = title, headings, summary
            page.fingerprint, page.stale = fingerprint, False
            page.last_observed_at, page.observation_count = now, page.observation_count + 1
        db.add(ApplicationObservationRow(id=uuid.uuid4().hex, application_id=app_id, page_id=page.id,
            source=source, source_ref=source_ref or None,
            fingerprint=fingerprint, confidence=CONFIDENCE[source], evidence=evidence, observed_at=now))
        current_keys = set()
        for item in clean_elements:
            key = element_identity(item)
            current_keys.add(key)
            row = (await db.execute(select(ApplicationElementRow).where(
                ApplicationElementRow.page_id == page.id, ApplicationElementRow.element_key == key
            ))).scalar_one_or_none()
            if row is None:
                db.add(ApplicationElementRow(id=uuid.uuid4().hex, page_id=page.id, element_key=key, **item, active=True, first_seen_at=now, last_seen_at=now))
            else:
                for field, value in item.items():
                    setattr(row, field, value)
                row.active, row.last_seen_at = True, now
        known = (await db.execute(select(ApplicationElementRow).where(ApplicationElementRow.page_id == page.id))).scalars().all()
        for row in known:
            if row.element_key not in current_keys:
                row.active = False
        for link in clean_links:
            if normalize_origin(link["url"]) != app.origin:
                continue
            edge = (await db.execute(select(ApplicationNavigationRow).where(
                ApplicationNavigationRow.application_id == app_id,
                ApplicationNavigationRow.source_page_url == page_url,
                ApplicationNavigationRow.target_page_url == link["url"],
                ApplicationNavigationRow.label == link["label"],
            ))).scalar_one_or_none()
            if edge is None:
                db.add(ApplicationNavigationRow(id=uuid.uuid4().hex, application_id=app_id,
                    source_page_url=page_url, target_page_url=link["url"], label=link["label"],
                    observed_count=1, last_observed_at=now))
            else:
                edge.observed_count += 1
                edge.last_observed_at = now
        await db.commit()
        return {"application_id": app_id, "page_id": page.id, "page_url": page_url,
            "fingerprint": fingerprint, "changed_since_previous_observation": changed,
            "observation_count": page.observation_count, "active_elements": len(clean_elements),
            "navigation_edges_observed": len(clean_links), "confidence": CONFIDENCE[source]}


@router.get("/applications/{app_id}/pages")
async def list_pages(app_id: str, request: Request):
    async with request.app.state.sessions() as db:
        await _application(db, app_id)
        rows = (await db.execute(select(ApplicationPageRow).where(
            ApplicationPageRow.application_id == app_id
        ).order_by(ApplicationPageRow.page_url))).scalars().all()
        return [{"id": p.id, "url": p.page_url, "title": p.title, "headings": p.headings,
            "summary": p.summary, "fingerprint": p.fingerprint, "stale": p.stale,
            "last_observed_at": p.last_observed_at.isoformat(), "observation_count": p.observation_count} for p in rows]



@router.get("/applications/{app_id}/pages/{page_id}/observations")
async def list_page_observations(app_id: str, page_id: str, request: Request):
    """Expose the immutable evidence trail behind a page's current knowledge."""
    async with request.app.state.sessions() as db:
        await _application(db, app_id)
        page = (await db.execute(select(ApplicationPageRow).where(
            ApplicationPageRow.id == page_id,
            ApplicationPageRow.application_id == app_id,
        ))).scalar_one_or_none()
        if page is None:
            raise HTTPException(404, "Application page not found")
        rows = (await db.execute(select(ApplicationObservationRow).where(
            ApplicationObservationRow.page_id == page_id
        ).order_by(ApplicationObservationRow.observed_at.desc()).limit(50))).scalars().all()
        return [{"id": row.id, "source": row.source, "source_ref": row.source_ref,
            "fingerprint": row.fingerprint, "confidence": row.confidence,
            "observed_at": row.observed_at.isoformat(), "evidence": row.evidence} for row in rows]


@router.get("/applications/{app_id}/graph")
async def application_graph(app_id: str, request: Request):
    async with request.app.state.sessions() as db:
        await _application(db, app_id)
        pages = (await db.execute(select(ApplicationPageRow).where(ApplicationPageRow.application_id == app_id))).scalars().all()
        edges = (await db.execute(select(ApplicationNavigationRow).where(ApplicationNavigationRow.application_id == app_id))).scalars().all()
        return {"nodes": [{"id": p.id, "url": p.page_url, "title": p.title, "stale": p.stale} for p in pages],
            "edges": [{"source": e.source_page_url, "target": e.target_page_url, "label": e.label, "observed_count": e.observed_count} for e in edges]}


@router.get("/applications/{app_id}/context")
async def application_context(app_id: str, request: Request, page_url: str | None = None):
    """Compact, evidence-backed context for planners/executors; never returns stale locators as current."""
    try:
        target = normalize_page_url(page_url) if page_url else None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    async with request.app.state.sessions() as db:
        app = await _application(db, app_id)
        stmt = select(ApplicationPageRow).where(ApplicationPageRow.application_id == app_id)
        if target:
            stmt = stmt.where(ApplicationPageRow.page_url == target)
        pages = (await db.execute(stmt.order_by(ApplicationPageRow.last_observed_at.desc()).limit(20))).scalars().all()
        result = []
        for page in pages:
            elements = (await db.execute(select(ApplicationElementRow).where(
                ApplicationElementRow.page_id == page.id, ApplicationElementRow.active == True
            ))).scalars().all() if not page.stale else []
            result.append({"url": page.page_url, "title": page.title, "headings": page.headings,
                "summary": page.summary, "stale": page.stale, "observed_at": page.last_observed_at.isoformat(),
                "elements": [{"role": e.role, "name": e.name, "tag": e.tag, "selector_hint": e.selector_hint, "href": e.href} for e in elements]})
        workflows = (await db.execute(select(ApplicationWorkflowRow).where(ApplicationWorkflowRow.application_id == app_id))).scalars().all()
        return {"application": {"id": app.id, "name": app.name, "origin": app.origin},
            "pages": result, "workflow_ids": [w.workflow_id for w in workflows],
            "notice": "Knowledge is advisory. Revalidate locators against the live DOM before acting."}


@router.post("/applications/{app_id}/workflows/{workflow_id}", status_code=201)
async def bind_workflow(app_id: str, workflow_id: str, request: Request):
    async with request.app.state.sessions() as db:
        app = await _application(db, app_id)
        workflow = (await db.execute(select(WorkflowRow).where(WorkflowRow.id == workflow_id))).scalar_one_or_none()
        if workflow is None:
            raise HTTPException(404, "Learned workflow not found in this workspace")
        if normalize_origin(workflow.origin) != app.origin:
            raise HTTPException(422, "Workflow origin does not match the application")
        existing = (await db.execute(select(ApplicationWorkflowRow).where(
            ApplicationWorkflowRow.application_id == app_id, ApplicationWorkflowRow.workflow_id == workflow_id
        ))).scalar_one_or_none()
        if existing:
            return {"application_id": app_id, "workflow_id": workflow_id, "created": False}
        db.add(ApplicationWorkflowRow(id=uuid.uuid4().hex, application_id=app_id, workflow_id=workflow_id))
        await db.commit()
        return {"application_id": app_id, "workflow_id": workflow_id, "created": True}


@router.post("/applications/{app_id}/refresh")
async def refresh_freshness(app_id: str, request: Request, max_age_days: int = 30):
    """Mark old knowledge stale; it is never silently promoted to current."""
    if not 1 <= max_age_days <= 365:
        raise HTTPException(422, "max_age_days must be between 1 and 365")
    cutoff = datetime.now(UTC) - timedelta(days=max_age_days)
    async with request.app.state.sessions() as db:
        await _application(db, app_id)
        pages = (await db.execute(select(ApplicationPageRow).where(
            ApplicationPageRow.application_id == app_id, ApplicationPageRow.last_observed_at < cutoff
        ))).scalars().all()
        for page in pages:
            page.stale = True
        await db.commit()
        return {"application_id": app_id, "marked_stale": len(pages), "max_age_days": max_age_days}
