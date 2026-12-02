"""Local, single-user investigation coordinator. Start one worker on loopback."""

import asyncio
import hashlib
import json
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .register import RegisterError, SignInRequired, browser_register_enabled, read_register
from .mock_profile import MOCK, REVISION, TAG

ROOT = Path(__file__).resolve().parents[1]
PROFILE = dict(application="Service Request Console", environment="Local",
               repo=MOCK, tag=TAG,
               url="http://127.0.0.1:8765/requests")


class PreflightError(Exception):
    pass


class SignInInProgress(RegisterError):
    code = "sharepoint_connecting"


def check_target(profile):
    def cmd(*args):
        return subprocess.check_output(args, cwd=profile["repo"], timeout=4,
                                       stderr=subprocess.DEVNULL, text=True).strip()

    try:
        tag = cmd("git", "rev-parse", "--verify", "refs/tags/" + profile["tag"] + "^{commit}")
        if (tag != REVISION or cmd("git", "rev-parse", "--show-toplevel") != str(profile["repo"])
                or cmd("git", "rev-parse", "HEAD") != tag or cmd("git", "status", "--porcelain")):
            raise PreflightError("The mock checkout must be clean and at " + profile["tag"] +
                                 ". No files or branches have been changed.")
        if sys.platform == "darwin":
            pid, = cmd("lsof", "-nP", "-tiTCP:8765", "-sTCP:LISTEN").splitlines()
            if "n" + str(profile["repo"]) not in cmd("lsof", "-a", "-p", pid, "-d", "cwd", "-Fn").splitlines():
                raise PreflightError("Port 8765 belongs to a different checkout.")
        with httpx.Client(timeout=3, trust_env=False) as client:
            resp = client.get("http://127.0.0.1:8765/api/health")
            resp.raise_for_status()
            if resp.json() != {"status": "ok", "version": profile["tag"][1:]}:
                raise PreflightError("The running app does not report the pinned version.")
    except (OSError, ValueError, subprocess.SubprocessError, httpx.HTTPError):
        raise PreflightError("Could not verify the local Service Request Console. Start it with make run in the pinned checkout.") from None
    return tag[:12]


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Start(EmptyRequest):
    defectId: str = Field(min_length=1, max_length=128)
    reportVersion: str = Field(pattern=r"^[0-9a-f]{64}$")


def report_version(row):
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Apply(EmptyRequest):
    branch: str = Field(min_length=1, max_length=1024)
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    patchSha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    targetToken: str = Field(pattern=r"^[0-9a-f]{64}$")


def save(directory, state):
    tmp = directory / "run.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(directory / "run.json")


def event(state, message):
    state["events"].append({"at": datetime.now(timezone.utc).isoformat(), "message": message})


REPAIR_ARTIFACTS = {"patch": ("patch.diff", "text/plain"), "after": ("after.png", "image/png"),
                    **{k: (f"tests-{k}.txt", "text/plain") for k in ("red", "green", "suite")}}


def create_app(runs_dir=ROOT / ".runs", register=read_register, engine=None, preflight=check_target, repairer=None,
               *, apply_repo=None, sharepoint_connect=None):
    running = {}
    lock = asyncio.Lock()
    register_lock = asyncio.Lock()
    connection = {"status": "idle"}
    connect_task = None
    needs_sign_in = False
    # Chosen at app startup, never from browser or register input.
    apply_repo = Path(apply_repo or PROFILE["repo"]).resolve()

    @asynccontextmanager
    async def lifespan(_):
        yield
        tasks = list(running.values())
        if connect_task is not None:
            tasks.append(connect_task)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @app.middleware("http")
    async def local_only(request: Request, next_call):
        if request.method == "POST":
            if (request.headers.get("origin") != str(request.base_url).rstrip("/")
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                return JSONResponse({"detail": "Start investigations from the local workbench."}, status_code=403)
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                return JSONResponse({"detail": "Expected JSON."}, status_code=415)
        response = await next_call(request)
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"})
        return response

    @app.get("/")
    def portal():
        return FileResponse(ROOT / "static" / "index.html")

    @app.exception_handler(RegisterError)
    async def register_error(_, err):
        return JSONResponse({"detail": str(err), "code": err.code}, status_code=503)

    async def register_data():
        nonlocal needs_sign_in
        async with register_lock:
            if connection["status"] == "connecting":
                raise SignInInProgress("Finish signing in to SharePoint in the dedicated Chrome window.")
            try:
                data = await asyncio.to_thread(register)
            except RegisterError as err:
                needs_sign_in = isinstance(err, SignInRequired)
                raise
            needs_sign_in = False
            return data

    @app.get("/api/defects")
    async def list_defects():
        data = await register_data()
        return {**data, "versions": {r["id"]: report_version(r) for r in data["defects"]}}

    async def finish_connection():
        nonlocal connection, needs_sign_in
        try:
            connector = sharepoint_connect
            if connector is None:
                from .sharepoint_online import connect_online as connector
            await connector()
        except RegisterError as err:
            needs_sign_in = isinstance(err, SignInRequired)
            connection = {"status": "failed", "code": err.code, "message": str(err)}
        except Exception:
            needs_sign_in = False
            connection = {"status": "failed", "code": RegisterError.code,
                          "message": "SharePoint connection could not be verified. Reload the register to try again."}
        else:
            needs_sign_in = False
            connection = {"status": "connected"}

    @app.get("/api/sharepoint/connect")
    async def connection_status():
        return connection

    @app.post("/api/sharepoint/connect", status_code=202)
    async def start_connection(body: EmptyRequest):
        nonlocal connection, connect_task
        async with register_lock:
            if not browser_register_enabled():
                raise HTTPException(409, "This register source does not use browser sign-in.")
            if connection["status"] == "connecting":
                return connection
            if not needs_sign_in:
                if connection["status"] == "connected":
                    return connection
                raise HTTPException(409, "Reload the register to check whether sign-in is needed.")
            connection = {"status": "connecting"}
            connect_task = asyncio.create_task(finish_connection())
            return connection

    def read(run_id):
        try:
            state = json.loads((runs_dir / str(run_id) / "run.json").read_text())
        except FileNotFoundError:
            raise HTTPException(404, "Investigation not found.") from None
        if state["status"] == "running" and str(run_id) not in running:
            state.update(status="needs_input", observation="The runner stopped before verification. Start a new investigation.")
        if (state.get("repair", {}).get("status") == "running" and str(run_id) not in running):
            state["repair"].update(status="needs_input", observation="Repair was interrupted. You can retry from the saved reproduction.")
        return state

    async def execute(defect, directory, state, write):
        def emit(message):
            event(state, message)
            write()
        try:
            if not defect.get("title") or not any(defect.get(k) for k in ("steps", "expected", "actual")):
                raise PreflightError("Add a title and a description of what to check, then retry.")
            if sum(len(str(value)) for value in defect.values()) > 20_000:
                raise PreflightError("The report is too long. Trim it to the relevant steps and expected behavior.")
            if any(defect.get(k, "").casefold() != PROFILE[k].casefold() for k in ("application", "environment")):
                raise PreflightError("No approved application profile for this application and environment.")
            revision = await asyncio.to_thread(preflight, PROFILE)
            state["baselineRevision"] = revision
            emit(f"Verified {PROFILE['application']} at {PROFILE['tag']} ({revision}) on loopback.")
            investigate = engine
            if investigate is None:
                from .engine import investigate
            async with asyncio.timeout(360):
                outcome = await investigate(defect, dict(PROFILE, revision=revision), directory, emit)
            status = outcome["status"]
            screenshot = bool(outcome.get("screenshot") and (directory / "screenshot.png").is_file())
            if status not in ("reproduced", "not_reproduced", "needs_input") or not outcome["observation"]:
                raise PreflightError("The runner did not return a usable observation.")
            if status != "needs_input" and not screenshot:
                raise PreflightError("A browser verdict requires a screenshot. No result was verified.")
            state.update(status=status, observation=outcome["observation"], suggestion=outcome.get("suggestion") or None,
                         screenshotUrl=f"/api/runs/{state['id']}/screenshot" if screenshot else None)
        except PreflightError as err:
            state.update(status="needs_input", observation=str(err))
        except TimeoutError:
            state.update(status="needs_input", observation="Investigation exceeded six minutes. No verdict was recorded.")
        except asyncio.CancelledError:
            state.update(status="needs_input", observation="Investigation interrupted before verification.")
            raise
        except Exception:
            state.update(status="needs_input", observation="The runner could not finish verification. Check the local setup and retry.")
        finally:
            emit({"reproduced": "Evidence saved for engineer review.", "not_reproduced": "Scenario checked; evidence saved.",
                  "needs_input": "Investigation stopped without a verdict."}[state["status"]])
            running.pop(state["id"], None)

    @app.post("/api/runs", status_code=202)
    async def start(body: Start):
        async with lock:
            if running:
                raise HTTPException(409, "Another investigation is already running.")
            data = await register_data()
            defect = next((r for r in data["defects"] if r["id"] == body.defectId), None)
            if not defect:
                raise HTTPException(404, "This defect is no longer in the register.")
            if report_version(defect) != body.reportVersion:
                raise HTTPException(409, "This report changed since you viewed it. Reload the register and review it before investigating.")
            run_id = str(uuid4())
            directory = runs_dir / run_id
            directory.mkdir(mode=0o700, parents=True)
            state = dict(id=run_id, defectId=defect["id"], status="running", observation=None, screenshotUrl=None,
                         source=data["source"], report=dict(defect),
                         events=[{"at": datetime.now(timezone.utc).isoformat(), "message": "Read the defect from " + data["source"] + "."}])

            def write():
                save(directory, state)

            write()
            running[run_id] = asyncio.create_task(execute(defect, directory, state, write))
            return state

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: UUID):
        return read(run_id)

    @app.get("/api/runs/{run_id}/screenshot")
    async def get_image(run_id: UUID):
        if not read(run_id)["screenshotUrl"]:
            raise HTTPException(404, "No screenshot for this investigation.")
        return FileResponse(runs_dir / str(run_id) / "screenshot.png", media_type="image/png")

    async def execute_repair(state, attempt):
        repair = state["repair"]
        def emit(message):
            event(repair, message)
            save(attempt.parent, state)

        try:
            revision = await asyncio.to_thread(preflight, PROFILE)
            if not state.get("baselineRevision"):
                raise PreflightError("This investigation predates repair evidence. Investigate the defect again first.")
            if revision != state["baselineRevision"]:
                raise PreflightError("The baseline has changed. Investigate the defect again before preparing a fix.")
            prepare = repairer
            if prepare is None:
                from .repair import prepare_fix as prepare
            async with asyncio.timeout(600):
                outcome = await prepare(state, dict(PROFILE, revision=revision), attempt, emit)
            if outcome.get("status") not in ("verified", "needs_input") or not outcome.get("observation"):
                raise PreflightError("The repair runner returned no usable verdict.")
            repair.update({k: outcome[k] for k in ("cause", "file", "line", "tests", "verification") if k in outcome})
            if outcome["status"] == "verified" and not (
                all((attempt / name).is_file() and (attempt / name).stat().st_size
                    for name, _ in REPAIR_ARTIFACTS.values()) and
                (attempt / "checkout").is_dir() and repair.get("cause") and repair.get("file") and repair.get("line") and
                all(repair.get("tests", {}).get(k) for k in ("red", "green", "suite")) and
                all(isinstance(repair.get("verification", {}).get(k), str) and repair["verification"][k].strip()
                    for k in ("before", "after")) and
                outcome.get("patchSha256") == hashlib.sha256((attempt / "patch.diff").read_bytes()).hexdigest()
            ):
                raise PreflightError("Verification evidence is incomplete. No fix was marked ready for review.")
            repair.update(status=outcome["status"], observation=outcome["observation"])
            if repair["status"] == "verified":
                repair["patchSha256"] = outcome["patchSha256"]
        except PreflightError as err:
            repair.update(status="needs_input", observation=str(err))
        except TimeoutError:
            repair.update(status="needs_input", observation="Repair verification exceeded ten minutes. No fix was verified.")
        except asyncio.CancelledError:
            repair.update(status="needs_input", observation="Repair interrupted. The original application was not changed.")
            raise
        except Exception:
            repair.update(status="needs_input", observation="Repair verification could not finish. Check the local setup and retry.")
        finally:
            prefix = f"/api/runs/{state['id']}/repair/{repair['attemptId']}/"
            available = {key: prefix + key for key, (name, _) in REPAIR_ARTIFACTS.items()
                         if (attempt / name).is_file() and (attempt / name).stat().st_size}
            repair.update(patchUrl=available.get("patch"), afterScreenshotUrl=available.get("after"),
                          testLogUrls={k: available[k] for k in ("red", "green", "suite") if k in available})
            if (attempt / "checkout").is_dir():
                repair["checkoutPath"] = str((attempt / "checkout").resolve())
            emit("Verification evidence is ready for engineer review." if repair["status"] == "verified" else
                 "Stopped without marking the fix verified.")
            running.pop(state["id"], None)

    @app.post("/api/runs/{run_id}/repair", status_code=202)
    async def start_repair(run_id: UUID, body: EmptyRequest):
        async with lock:
            state = read(run_id)
            directory = runs_dir / str(run_id)
            if state["status"] != "reproduced" or not state["screenshotUrl"] or not (directory / "screenshot.png").is_file():
                raise HTTPException(409, "A reproduced defect with browser evidence is required before preparing a fix.")
            if state.get("repair", {}).get("status") in ("running", "verified"):
                return state
            if running:
                raise HTTPException(409, "Another investigation or repair is already running.")
            attempt_id = str(uuid4())
            attempt = directory / ("repair-" + attempt_id)
            attempt.mkdir(mode=0o700)
            state["repair"] = dict(status="running", attemptId=attempt_id, events=[], beforeScreenshotUrl=state["screenshotUrl"])
            event(state["repair"], "Starting repair verification from the saved reproduction.")
            save(directory, state)
            running[str(run_id)] = asyncio.create_task(execute_repair(state, attempt))
            return state

    def verified_attempt(run_id, attempt_id):
        state = read(run_id)
        repair = state.get("repair", {})
        if repair.get("attemptId") != str(attempt_id):
            raise HTTPException(404, "Repair attempt not found.")
        if (state["status"] != "reproduced" or repair["status"] != "verified"
                or not state.get("baselineRevision")):
            raise HTTPException(409, "Only a verified fix for the approved reproduction can be applied.")
        if pending := repair.get("applyPending"):
            where = (f"{pending['repo']} (branch {pending['branch']})"
                     if isinstance(pending, dict) else "the target checkout")
            raise HTTPException(409, f"An apply was started but not confirmed. Inspect git status in {where} before doing anything else.")
        return state, repair, runs_dir / str(run_id) / ("repair-" + str(attempt_id))

    def apply_target(repair, attempt):
        from .patch_apply import ApplyError, inspect_branches, verified_digest

        try:
            if not repair.get("patchSha256"):
                raise ApplyError("This older run has no recorded diff fingerprint. Investigate again before applying a fix.")
            digest = verified_digest(apply_repo, attempt)
            if repair["patchSha256"] != digest:
                raise ApplyError("The diff has changed since verification. Prepare a fresh fix.")
            return {**inspect_branches(apply_repo, attempt=attempt), "patchSha256": digest}
        except ApplyError as err:
            raise HTTPException(409, str(err)) from None

    @app.get("/api/runs/{run_id}/repair/{attempt_id}/apply-target")
    async def preview_apply(run_id: UUID, attempt_id: UUID):
        _, repair, attempt = verified_attempt(run_id, attempt_id)
        return await asyncio.to_thread(apply_target, repair, attempt)

    @app.post("/api/runs/{run_id}/repair/{attempt_id}/apply")
    async def apply_changes(run_id: UUID, attempt_id: UUID, body: Apply):
        from .patch_apply import ApplyError, apply_verified

        async with lock:
            state, repair, attempt = verified_attempt(run_id, attempt_id)
            if receipt := repair.get("applied"):
                if (receipt["branch"] != body.branch or receipt["revision"] != body.revision
                        or repair["patchSha256"] != body.patchSha256
                        or receipt.get("targetToken", body.targetToken) != body.targetToken):
                    raise HTTPException(409, f"This fix was already applied to {receipt['branch']}. No other branch was changed.")
                return state  # The same operation stays complete even after a subsequent edit or commit.
            if running:
                raise HTTPException(409, "Wait for the active investigation or repair to finish before applying.")
            inventory = await asyncio.to_thread(apply_target, repair, attempt)
            target = next((row for row in inventory["branches"] if row["branch"] == body.branch), None)
            if (not target or target["revision"] != body.revision or target["targetToken"] != body.targetToken
                    or inventory["patchSha256"] != body.patchSha256):
                raise HTTPException(409, "The selected branch, checkout, or diff changed. Refresh the branches and review the target again.")
            if target["reason"]:
                raise HTTPException(409, target["reason"])
            # Persist intent first so a lost response or interrupted process cannot
            # silently reapply over subsequent edits. Known conflicts are retryable.
            repair["applyPending"] = {key: target[key] for key in ("branch", "repo")}
            save(attempt.parent, state)
            try:
                await asyncio.to_thread(apply_verified, apply_repo, attempt, state["baselineRevision"],
                                        body.patchSha256, target)
            except ApplyError as err:
                del repair["applyPending"]
                save(attempt.parent, state)
                raise HTTPException(409, str(err)) from None
            del repair["applyPending"]
            repair["applied"] = {k: target[k] for k in ("repo", "branch", "revision", "targetToken")}
            repair["applied"]["at"] = datetime.now(timezone.utc).isoformat()
            event(repair, f"Applied the changes to local branch {target['branch']}. Nothing was staged or committed.")
            save(attempt.parent, state)
            return state

    @app.get("/api/runs/{run_id}/repair/{attempt_id}/{artifact}")
    async def repair_artifact(run_id: UUID, attempt_id: UUID, artifact: str):
        repair = read(run_id).get("repair", {})
        if repair.get("attemptId") != str(attempt_id) or artifact not in REPAIR_ARTIFACTS:
            raise HTTPException(404, "Evidence not found.")
        name, mime = REPAIR_ARTIFACTS[artifact]
        path = runs_dir / str(run_id) / ("repair-" + str(attempt_id)) / name
        if repair["status"] == "running" or not path.is_file():
            raise HTTPException(404, "This evidence is not available.")
        return FileResponse(path, media_type=mime)

    return app


app = create_app()
