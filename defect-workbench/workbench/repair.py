"""Propose and verify a source patch against the original browser scenario, never the original checkout."""

import asyncio
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import tarfile
from collections import Counter
from contextlib import closing
from pathlib import Path

from .engine import Inconclusive, replay
from .planner import PlannerError
from .repair_proposal import MOCK, REVISION, apply_proposal, propose_repair


def _checkout(repo: Path, checkout: Path) -> None:
    checkout.mkdir(mode=0o700)
    archive = subprocess.check_output(["git", "-C", str(repo), "--no-replace-objects",
                                       "archive", "--format=tar", REVISION],
                                      env={"PATH": os.defpath, "GIT_CONFIG_GLOBAL": os.devnull,
                                           "GIT_CONFIG_NOSYSTEM": "1"},
                                      stderr=subprocess.DEVNULL, timeout=10)
    with tarfile.open(fileobj=io.BytesIO(archive)) as source:
        source.extractall(checkout, filter="data")


def _scenario(directory: Path) -> dict:
    if directory.is_symlink():
        raise Inconclusive("The saved browser scenario is not in its expected evidence directory.")
    path = directory / "scenario.json"
    if (path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000
            or not _screenshot(directory / "screenshot.png")):
        raise Inconclusive("The original scenario or screenshot is missing. Investigate again before preparing a fix.")
    scenario = json.loads(path.read_bytes())
    if (not isinstance(scenario, dict) or scenario.get("version") != 2 or scenario.get("status") != "reproduced"
            or not isinstance(scenario.get("actions"), list) or not isinstance(scenario.get("check"), dict)
            or scenario.get("revision") not in (REVISION, REVISION[:12])):
        raise Inconclusive("This run has no replayable scenario for the pinned build. Investigate again before preparing a fix.")
    return scenario


def _screenshot(path: Path) -> bool:
    if not path.is_file() or path.is_symlink() or not 8 < path.stat().st_size <= 5_000_000:
        return False
    with path.open("rb") as file:
        return file.read(8) == b"\x89PNG\r\n\x1a\n"


def _expected_rows(checkout, scenario):
    """A passing filter check must not hide or duplicate valid requests. Use the immutable fixture, not candidate code."""
    if scenario["check"].get("kind") != "rows_match":
        return None
    fields = {"Team": 1, "Owner": 2, "Status": 3}
    try:
        filters = {fields[a["target"]]: a["value"] for a in scenario["actions"] if a["op"] == "select"}
        if not filters or len(filters) != len(scenario["actions"]):
            raise ValueError
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript((checkout / "backend/seed.sql").read_text())
            return Counter(row[0] for row in db.execute("SELECT id, team, owner, status FROM requests")
                           if all(row[index] == value for index, value in filters.items()))
    except (KeyError, TypeError, ValueError, sqlite3.Error):
        raise Inconclusive("The saved filter expectation could not be checked against the original seeded requests.") from None


def _confirm_rows(snapshot, expected):
    if expected is None:
        return
    try:
        index = snapshot["headers"].index("Request")
        ids = []
        for row in snapshot["rows"]:
            identifier, = re.findall(r"SR-\d+", row[index])
            ids.append(identifier)
        if not expected or Counter(ids) != expected:
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError):
        raise Inconclusive("The candidate did not display every expected request exactly once. The patch was not verified.") from None


async def _regression(report, profile, checkout, repo, scenario, directory, emit, *, baseline):
    from .candidate_sandbox import serve
    async with serve(checkout, repo) as url:
        # Replay uses the saved actions, viewport and check. Never let the proposed patch choose the test.
        outcome = await replay(report, dict(profile, url=url), directory, emit, scenario)
    result_path = directory / "after.json"
    if (not _screenshot(directory / "after.png") or not result_path.is_file() or result_path.is_symlink()
            or result_path.stat().st_size > 1_000_000):
        raise Inconclusive("The browser could not collect complete replay evidence. No fix was verified.")
    result = json.loads(result_path.read_bytes())
    observation = outcome.get("observation")
    status = "reproduced" if baseline else "not_reproduced"
    if (not isinstance(observation, str) or not observation.strip() or outcome.get("screenshot") is not True
            or outcome.get("status") != status or result.get("status") != status or result.get("version") != 2
            or result.get("actions") != scenario["actions"] or result.get("check") != scenario["check"]):
        raise Inconclusive(("The reported defect was not reproduced on the unchanged build. " if baseline
                            else "The original scenario did not pass on the proposed fix. ")
                           + str(observation or "The browser evidence was inconclusive.")[:900])
    return observation[:1600]


async def prepare_fix(run: dict, profile: dict, directory: Path, emit) -> dict:
    from .candidate_sandbox import SandboxError, build, suite
    from .patch_apply import ApplyError, make_patch
    result = {"status": "needs_input", "tests": {}}
    try:
        repo, report = Path(profile["repo"]), run["report"]
        if (run.get("status") != "reproduced" or str(report.get("application")).strip().casefold() != "service request console"
                or str(report.get("environment")).strip().casefold() != "local" or repo.resolve() != MOCK
                or profile.get("tag") != "v1.2.0" or profile.get("revision") not in (REVISION, REVISION[:12])):
            raise Inconclusive("Prepare a fix requires a reproduced defect on the registered local application revision.")
        original = _scenario(directory.parent)
        checkout = directory / "checkout"
        emit("Creating an isolated copy of the exact application build used in the investigation.")
        await asyncio.to_thread(_checkout, repo, checkout)
        expected_rows = _expected_rows(checkout, original)
        baseline = directory / "baseline"
        baseline.mkdir(mode=0o700)
        emit("Building the unchanged application and replaying the original scenario.")
        await build(checkout, repo, baseline)
        before = await _regression(report, profile, checkout, repo, original, baseline, emit, baseline=True)
        tests = result["tests"]
        tests["red"] = "Original scenario reproduced: " + before
        (directory / "tests-red.txt").write_text(tests["red"] + "\n", encoding="utf-8")
        emit("The unchanged build reproduces the defect. Diagnosing it against the source and screenshot.")
        red = json.loads((baseline / "after.json").read_bytes())
        proposal = await propose_repair(checkout, report, red, baseline / "after.png")
        await asyncio.to_thread(apply_proposal, checkout, proposal)
        result.update({key: proposal[key] for key in ("cause", "file", "line")})
        patch = await asyncio.to_thread(make_patch, repo, checkout)
        (directory / "patch.diff").write_bytes(patch)
        emit("Building and testing the isolated candidate; the original checkout is untouched.")
        await build(checkout, repo, directory)
        tests["suite"] = await suite(checkout, repo, directory)
        emit(tests["suite"])
        emit("Replaying the original actions and checking the same expectation against the candidate.")
        after = await _regression(report, profile, checkout, repo, original, directory, emit, baseline=False)
        _confirm_rows(json.loads((directory / "after.json").read_bytes()), expected_rows)
        if (original["check"].get("kind") == "screen"
                and (baseline / "after.png").read_bytes() == (directory / "after.png").read_bytes()):
            raise Inconclusive("The before and after screenshots are identical. A visual change was not verified.")
        if await asyncio.to_thread(make_patch, repo, checkout) != patch:
            raise Inconclusive("Candidate source changed during verification. The patch was not verified.")
        tests["green"] = "Original scenario passes: " + after
        (directory / "tests-green.txt").write_text(tests["green"] + "\n", encoding="utf-8")
        result.update(status="verified", verification={"before": before, "after": after},
                      patchSha256=hashlib.sha256(patch).hexdigest(),
                      observation="The same scenario failed on the unchanged build and passed on the candidate. "
                                  "The application tests passed. Review the source diff and both browser captures.")
    except (Inconclusive, PlannerError, ApplyError, SandboxError) as exc:
        result["observation"] = str(exc)
    except TimeoutError:
        result["observation"] = "Verification timed out. No patch was verified or applied to the original checkout."
    except (OSError, subprocess.SubprocessError, tarfile.TarError):
        result["observation"] = "Local verification could not finish. Check the pinned checkout, dependencies and evidence."
    except (KeyError, TypeError, ValueError):
        result["observation"] = "The saved scenario or proposal could not be verified. Start a fresh investigation."
    return result
