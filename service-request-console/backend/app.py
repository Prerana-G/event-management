from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .store import FilterOptions, RequestStore, ServiceRequest


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    with TemporaryDirectory(prefix="service-request-console-") as directory:
        app.state.store = RequestStore(Path(directory) / "requests.sqlite")
        yield


app = FastAPI(title="Service Request Console", version="1.2.0", lifespan=lifespan)


class RequestList(BaseModel):
    items: list[ServiceRequest]
    total: int


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": app.version}


@app.get("/api/filters")
def filters(request: Request) -> FilterOptions:
    return request.app.state.store.filter_options()


@app.get("/api/requests")
def requests(
    request: Request,
    team: Optional[str] = None,
    owner: Optional[str] = None,
    status: Optional[str] = None,
) -> RequestList:
    items = request.app.state.store.find(team, owner, status)
    return RequestList(items=items, total=len(items))


dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if (dist / "index.html").is_file():
    @app.get("/requests", include_in_schema=False)
    def request_queue() -> FileResponse:
        return FileResponse(dist / "index.html")

    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
