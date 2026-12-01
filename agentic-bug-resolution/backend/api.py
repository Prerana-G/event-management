import asyncio
import fcntl
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .models import Import, Registration, Ticket
from .repos import Catalog
from .store import Run, inside, scrub
from .trackers import import_ticket
from .workflow import Investigator

ROOT = Path(__file__).resolve().parents[1]
ACTIVE = {
    "Queued",
    "Finding repository",
    "Reading code",
    "Reproducing",
    "Repairing",
    "Verifying",
}


class Start(BaseModel):
    repository_id: str | None = None


def application(root=None, config=None, agent=None):
    root = Path(root or os.environ.get("ABR_RUNS", ROOT / "runs")).resolve()
    catalog = Catalog(
        root, Path(config or os.environ.get("ABR_CONFIG", ROOT / "config.json"))
    )
    worker = Investigator(catalog, agent) if agent else Investigator(catalog)
    tasks = {}
    lane = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (root / ".worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for p in root.glob("*/metadata.json"):
                run = Run(root, p.parent.name)
                run.repair_event_tail()
                if run.meta["status"] in ACTIVE:
                    run.status(
                        "Interrupted",
                        "Server restarted. Start a new investigation to retry.",
                    )
            try:
                yield
            finally:
                for task in list(tasks.values()):
                    task.cancel()
                await asyncio.gather(*tasks.values(), return_exceptions=True)

    api = FastAPI(title="Agentic Bug Resolution", lifespan=lifespan)
    api.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @api.middleware("http")
    async def local_ui(req, call_next):
        if req.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = req.headers.get("origin")
            if origin and origin not in {
                f"http://{h}:{port}"
                for h in ("localhost", "127.0.0.1")
                for port in (5173, 8000)
            }:
                return JSONResponse({"detail": "Use the local workbench"}, 403)
            if "application/json" not in req.headers.get("content-type", ""):
                return JSONResponse({"detail": "Expected application/json"}, 415)
        return await call_next(req)

    @api.exception_handler(ValueError)
    async def invalid(req, exc):
        return JSONResponse({"detail": scrub(str(exc))}, 400)

    def get(run_id):
        run = Run(root, run_id.hex)
        if not (run.dir / "metadata.json").is_file():
            raise HTTPException(404, "Unknown ticket")
        return run

    @api.get("/api/runs")
    def inbox():
        return sorted(
            (Run(root, p.parent.name).detail() for p in root.glob("*/metadata.json")),
            key=lambda r: r["created"],
            reverse=True,
        )

    @api.post("/api/runs", status_code=201)
    async def create(ticket: Ticket):
        return Run.create(root, ticket).detail()

    @api.post("/api/import")
    async def load(request: Import):
        try:
            ticket = await import_ticket(request, catalog.settings())
            return scrub(ticket.model_dump())
        except (KeyError, IndexError, OSError) as exc:
            raise HTTPException(
                400, "Tracker response or configuration is incomplete"
            ) from exc
        except Exception as exc:
            raise HTTPException(400, scrub(str(exc))) from exc

    @api.get("/api/catalog")
    async def entries():
        return {
            "repositories": catalog.entries(),
            "workspaces": catalog.settings().get("workspaces", []),
        }

    @api.post("/api/catalog/{kind}")
    async def register(kind: str, item: Registration):
        if kind not in {"repositories", "workspaces"}:
            raise HTTPException(404)
        try:
            catalog.register(item, workspace=kind == "workspaces")
        except OSError as exc:
            raise HTTPException(400, "Local location cannot be opened") from exc
        return await entries()

    @api.get("/api/runs/{run_id}")
    def detail(run_id: UUID):
        return get(run_id).detail()

    @api.post("/api/runs/{run_id}/investigate", status_code=202)
    async def start(run_id: UUID, body: Start):
        run = get(run_id)
        if run.id in tasks or run.meta["status"] in ACTIVE:
            raise HTTPException(409, "Investigation is already active")
        if run.meta["status"] not in {"Inbox", "Choose repository"}:
            original = run
            run = Run.create(root, Ticket.model_validate(original.detail()["ticket"]))
            run.update(previous_run=original.id)

        async def work():
            try:
                async with lane:
                    await worker.investigate(run, body.repository_id)
            finally:
                tasks.pop(run.id, None)

        run.status("Queued")
        tasks[run.id] = asyncio.create_task(work())
        return run.detail()

    @api.get("/api/runs/{run_id}/events")
    async def events(run_id: UUID, req: Request):
        run = get(run_id)
        try:
            offset = max(0, int(req.headers.get("last-event-id", "0")))
        except ValueError:
            offset = 0

        async def stream():
            with (run.dir / "events.jsonl").open("rb") as f:
                f.seek(min(offset, f.seek(0, 2)))
                idle = 0
                while not await req.is_disconnected():
                    pos = f.tell()
                    line = f.readline()
                    if line.endswith(b"\n"):
                        yield f"id: {f.tell()}\ndata: {line.decode().strip()}\n\n"
                        idle = 0
                    else:
                        f.seek(pos)
                        idle += 1
                        if idle % 30 == 0:
                            yield ": heartbeat\n\n"
                        await asyncio.sleep(0.4)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @api.get("/api/runs/{run_id}/artifacts/{name:path}")
    def artifact(run_id: UUID, name: str):
        run = get(run_id)
        if name.split("/")[0] not in {
            "logs",
            "patches",
            "tests",
            "traces",
            "screenshots",
        }:
            raise HTTPException(404)
        path = inside(run.dir, name)
        if (
            not path.is_file()
            or path.parent != run.dir / name.split("/")[0]
            or ".." in Path(name).parts
        ):
            raise HTTPException(404)
        return FileResponse(
            path, filename=path.name, headers={"X-Content-Type-Options": "nosniff"}
        )

    return api


app = application()
