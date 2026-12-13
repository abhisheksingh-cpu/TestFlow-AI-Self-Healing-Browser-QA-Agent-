"""REST endpoints plus the SSE stream. Routes only translate HTTP <-> our services."""

import asyncio
import json
import secrets
import io
import zipfile
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from app.api.auth import require_api_key
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse

from app.agent.approval import ApprovalGate
from app.api.deps import get_gate, get_manager, get_repo, get_suite_manager, rate_limit
from app.codegen.report import markdown_report
from app.codegen.script import generate_script, script_filename
from app.db.repository import RunRepository
from app.demo import SCENARIOS, DemoError, resolve
from app.models.api import (
    AppConfig,
    ApprovalDecision,
    CreateRunRequest,
    CreateSuiteRequest,
    CreateRunResponse,
    PendingApproval,
    RunDetail,
    RunSummary,
    SaveTestRequest,
    SavedTest,
    ScenarioInfo,
    SuiteExecution,
    TestSuite,
)
from app.runner import RunManager
from app.suite_runner import SuiteRunManager
from app.security import UrlNotAllowedError

router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_api_key)],
)

# run ids are uuid4 hex; validating the shape also blocks path traversal in file routes
RunId = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]
SuiteId = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]
SuiteExecutionId = Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")]
POLL_SECONDS = 0.5
KEEPALIVE_EVERY = 30  # idle polls (about 15 seconds)
ACTIVE = ("queued", "running", "needs_approval")


@router.get("/config", response_model=AppConfig)
async def app_config(request: Request) -> AppConfig:
    """Tells the dashboard whether this is the public demo or a normal install."""
    settings = request.app.state.settings
    return AppConfig(
        demo_mode=settings.demo_mode,
        replay=bool(settings.llm_cassette_path) and settings.llm_cassette_mode == "replay",
        scenarios=[
            ScenarioInfo(id=s.id, title=s.title, description=s.description, goal=s.goal)
            for s in SCENARIOS
        ] if settings.demo_mode else [],
    )


@router.post("/runs", status_code=202, response_model=CreateRunResponse, dependencies=[Depends(rate_limit)])
async def create_run(
    body: CreateRunRequest, request: Request, manager: RunManager = Depends(get_manager)
) -> CreateRunResponse:
    settings = request.app.state.settings

    if not settings.demo_mode:
        if not settings.api_key:
            raise HTTPException(
                status_code=503,
                detail="Live API authentication is not configured",
            )

        supplied_key = request.headers.get("X-API-Key", "")
        if not secrets.compare_digest(supplied_key, settings.api_key):
            raise HTTPException(
                status_code=401,
                detail="Invalid or missing API key",
            )

    if settings.demo_mode:
        try:
            body = resolve(body, settings.demo_base_url)
        except DemoError as exc:
            raise HTTPException(status_code=403 if body.scenario is None else 422, detail=str(exc)) from None
    elif body.scenario is not None:
        raise HTTPException(status_code=422, detail="Scenarios are only available in demo mode")
    try:
        run_id = await manager.start_run(body)
    except UrlNotAllowedError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return CreateRunResponse(run_id=run_id, status="queued")


@router.get("/runs", response_model=list[RunSummary])
async def list_runs(repo: RunRepository = Depends(get_repo)) -> list[RunSummary]:
    return await repo.list_runs()


@router.post("/saved-tests", response_model=SavedTest, status_code=201)
async def create_saved_test(body: SaveTestRequest, repo: RunRepository = Depends(get_repo)) -> SavedTest:
    """Save a reusable test definition. Credential values are deliberately never accepted."""
    return await repo.create_saved_test(body.name.strip(), str(body.url), body.goal.strip())


@router.get("/saved-tests", response_model=list[SavedTest])
async def list_saved_tests(repo: RunRepository = Depends(get_repo)) -> list[SavedTest]:
    return await repo.list_saved_tests()


@router.delete("/saved-tests/{test_id}", status_code=204)
async def delete_saved_test(test_id: Annotated[str, Path(pattern=r"^[a-f0-9]{32}$")], repo: RunRepository = Depends(get_repo)) -> None:
    if not await repo.delete_saved_test(test_id):
        raise HTTPException(status_code=404, detail="Saved test not found")


@router.post("/suites", response_model=TestSuite, status_code=201)
async def create_suite(body: CreateSuiteRequest, repo: RunRepository = Depends(get_repo)) -> TestSuite:
    """Create a named collection of saved tests. Test definitions remain independently reusable."""
    existing = await repo.get_saved_tests_by_ids(body.test_ids)
    if len(existing) != len(body.test_ids):
        raise HTTPException(status_code=422, detail="One or more saved tests no longer exist")
    return await repo.create_suite(body.name.strip(), body.test_ids)


@router.get("/suites", response_model=list[TestSuite])
async def list_suites(repo: RunRepository = Depends(get_repo)) -> list[TestSuite]:
    return await repo.list_suites()


@router.delete("/suites/{suite_id}", status_code=204)
async def delete_suite(suite_id: SuiteId, repo: RunRepository = Depends(get_repo)) -> None:
    if not await repo.delete_suite(suite_id):
        raise HTTPException(status_code=404, detail="Test suite not found")


@router.post(
    "/suites/{suite_id}/executions",
    status_code=202,
    response_model=SuiteExecution,
    dependencies=[Depends(rate_limit)],
)
async def start_suite_execution(
    suite_id: SuiteId,
    request: Request,
    manager: SuiteRunManager = Depends(get_suite_manager),
) -> SuiteExecution:
    """Start a sequential suite run that continues on the server if the dashboard closes."""
    if request.app.state.settings.demo_mode:
        raise HTTPException(status_code=403, detail="Suite execution is disabled in the public demo")
    try:
        execution = await manager.start(suite_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if execution is None:
        raise HTTPException(status_code=404, detail="Test suite not found")
    return execution


@router.get("/suites/{suite_id}/executions", response_model=list[SuiteExecution])
async def list_suite_executions(
    suite_id: SuiteId,
    repo: RunRepository = Depends(get_repo),
) -> list[SuiteExecution]:
    if await repo.get_suite(suite_id) is None:
        raise HTTPException(status_code=404, detail="Test suite not found")
    return await repo.list_suite_executions(suite_id)


@router.get("/suite-executions/{execution_id}", response_model=SuiteExecution)
async def get_suite_execution(
    execution_id: SuiteExecutionId,
    repo: RunRepository = Depends(get_repo),
) -> SuiteExecution:
    execution = await repo.get_suite_execution(execution_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Suite execution not found")
    return execution


@router.get("/stats")
async def stats(repo: RunRepository = Depends(get_repo)) -> dict:
    """Monitoring: status mix, latency percentiles, tokens and cost over recent runs."""
    return await repo.stats()


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: RunId, repo: RunRepository = Depends(get_repo)) -> RunDetail:
    run = await repo.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: RunId, manager: RunManager = Depends(get_manager)) -> dict:
    if not await manager.cancel(run_id):
        raise HTTPException(status_code=409, detail="Run is not active")
    return {"cancelled": True}


@router.get("/runs/{run_id}/approval", response_model=PendingApproval)
async def get_approval(run_id: RunId, gate: ApprovalGate = Depends(get_gate)) -> PendingApproval:
    """The risky action this run is waiting on (404 if it is not waiting)."""
    info = gate.pending(run_id)
    if info is None:
        raise HTTPException(status_code=404, detail="No approval pending for this run")
    return PendingApproval(**info)


@router.post("/runs/{run_id}/approval")
async def decide_approval(run_id: RunId, body: ApprovalDecision, gate: ApprovalGate = Depends(get_gate)) -> dict:
    if not gate.resolve(run_id, body.approved):
        raise HTTPException(status_code=409, detail="No approval pending for this run")
    return {"approved": body.approved}


async def _finished_run(repo: RunRepository, run_id: str) -> RunDetail:
    run = await repo.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    if run.status in ACTIVE:
        raise HTTPException(status_code=409, detail="Run has not finished yet")
    return run


@router.get("/runs/{run_id}/script")
async def run_script(run_id: RunId, repo: RunRepository = Depends(get_repo)) -> PlainTextResponse:
    """A Playwright test that replays this run with no AI."""
    run = await _finished_run(repo, run_id)
    return PlainTextResponse(
        generate_script(run),
        media_type="text/x-python",
        headers={"Content-Disposition": f'attachment; filename="{script_filename(run)}"'},
    )


@router.get("/runs/{run_id}/report")
async def run_report(
    run_id: RunId,
    repo: RunRepository = Depends(get_repo),
    format: Annotated[Literal["md", "json"], Query()] = "md",
):
    run = await _finished_run(repo, run_id)
    if format == "json":
        return run
    return PlainTextResponse(markdown_report(run), media_type="text/markdown")


@router.get("/runs/{run_id}/evidence")
async def run_evidence_bundle(run_id: RunId, request: Request, repo: RunRepository = Depends(get_repo)) -> Response:
    """Download a portable evidence bundle for a completed run."""
    run = await _finished_run(repo, run_id)
    data_dir = request.app.state.settings.data_dir
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("report.md", markdown_report(run))
        bundle.writestr("run.json", run.model_dump_json(indent=2))
        screenshot_dir = data_dir / "runs" / run_id
        for step in run.steps:
            if step.screenshot_url:
                screenshot_path = screenshot_dir / f"step_{step.index}.png"
                if screenshot_path.is_file():
                    bundle.write(screenshot_path, f"screenshots/step_{step.index}.png")
        bundle.writestr("README.txt", "TestFlow evidence bundle\n\nreport.md: human-readable execution report\nrun.json: structured run, step, and metric data\nscreenshots/: captured browser evidence when available\n")
    filename = f"testflow-evidence-{run_id[:8]}.zip"
    return Response(content=archive.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/runs/{run_id}/steps/{index}/screenshot")
async def step_screenshot(run_id: RunId, index: int, request: Request) -> FileResponse:
    path = request.app.state.settings.data_dir / "runs" / run_id / f"step_{index}.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(path, media_type="image/png")


@router.get("/runs/{run_id}/events")
async def run_events(run_id: RunId, request: Request, repo: RunRepository = Depends(get_repo)) -> StreamingResponse:
    """Server-Sent Events. Reconnecting clients send Last-Event-ID and receive only what they missed."""
    if await repo.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")
    header = request.headers.get("last-event-id", "")
    last_id = int(header) if header.isdigit() else 0

    async def stream() -> AsyncIterator[str]:
        nonlocal last_id
        idle = 0
        while not await request.is_disconnected():
            status = await repo.get_status(run_id)
            events = await repo.get_events_after(run_id, last_id)
            for event in events:
                last_id = event.id
                yield f"id: {event.id}\nevent: {event.type}\ndata: {json.dumps(event.data)}\n\n"
                if event.type == "run_finished":
                    return
            if events:
                idle = 0
                continue
            if status not in ACTIVE:
                return
            idle += 1
            if idle % KEEPALIVE_EVERY == 0:
                yield ": keepalive\n\n"
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
