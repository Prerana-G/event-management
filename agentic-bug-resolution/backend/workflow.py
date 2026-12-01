import asyncio
import hashlib
import re
import tempfile
from pathlib import Path

from .agent import invoke
from .models import Plan, Ticket
from .repos import git, patch, prepare
from .runner import Checks
from .store import atomic, inside, read, save, scrub


def test_path(path):
    return bool(
        re.search(
            r"(^|/)(__tests__|tests?|specs?)(/|$)|[._-](test|spec)[._-]|(^|/)test_",
            path,
            re.IGNORECASE,
        )
    )


def private_file(name):
    p = Path(name)
    return any(
        part in {".ssh", ".aws", ".venv", "node_modules"} for part in p.parts
    ) or (
        p.name in {".npmrc", ".pypirc", ".netrc", "credentials.json", "auth.json"}
        or (
            p.name.startswith(".env")
            and p.suffix not in {".example", ".sample", ".template"}
        )
        or p.suffix.lower() in {".pem", ".key", ".sqlite", ".sqlite3", ".db", ".p12"}
    )


def files(checkout, *args):
    return [x.decode() for x in git(checkout, *args).split(b"\0") if x]


def add_regression(project, reg):
    path = inside(project, reg.path)
    if ".git" in Path(reg.path).parts or private_file(reg.path) or path.exists():
        raise ValueError("Frozen regression must be a new project test file")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(reg.content + ("" if reg.content.endswith("\n") else "\n"))


def collect_patch(run, checkout, base, plan, diagnosis):
    data = patch(checkout, base)
    changed = files(checkout, "diff", "--cached", "--name-only", "-z", base)
    if not data:
        raise ValueError("Repair produced an empty patch")
    if any(private_file(n) for n in changed) or scrub(
        data.decode(errors="replace")
    ) != data.decode(errors="replace"):
        raise ValueError(
            "Patch contains private data; review the isolated checkout locally"
        )
    if plan.regression:
        reg = plan.regression
        if (
            inside(checkout, reg.path).read_text().rstrip("\n")
            != reg.content.rstrip("\n")
            or reg.path not in changed
        ):
            raise ValueError("Repair changed or omitted the frozen regression test")
    for n in changed:
        if (
            n != (plan.regression.path if plan.regression else "")
            and test_path(n)
            and git(checkout, "ls-tree", base, "--", n)
        ):
            raise ValueError("Repair altered an existing test: " + n)
    if diagnosis.file not in changed:
        raise ValueError("Diagnosis must identify a changed source file")
    atomic(run.dir / "patches/fix.patch", data)
    return data, changed


class Investigator:
    def __init__(self, catalog, agent=invoke):
        self.catalog = catalog
        self.agent = agent

    async def investigate(self, run, selection=None):
        try:
            await self.work(run, selection)
        except asyncio.CancelledError:
            run.status("Interrupted", "Worker stopped during investigation")
            raise
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
            run.status("Blocked", scrub(reason)[:2500])

    async def work(self, run, selection):
        ticket = Ticket.model_validate(read(run.dir / "ticket.json"))
        run.status("Finding repository")
        entries = self.catalog.entries()
        if selection:
            repo = next((r for r in entries if r["id"] == selection), None)
            if not repo:
                raise ValueError("Choose a currently registered repository")
            candidate = next(
                (c for c in run.meta.get("candidates", []) if c["id"] == selection), {}
            )
            reasons = ["Selected by engineer", *candidate.get("reasons", [])]
        else:

            def unavailable(name, reason):
                run.event("repository", f"Could not inspect {name}", detail=reason)

            candidates = await asyncio.to_thread(
                self.catalog.match, ticket, unavailable
            )
            if len(candidates) != 1:
                run.status(
                    "Choose repository",
                    "Several projects match"
                    if candidates
                    else "No matching project. Select or register a repository.",
                    candidates=candidates,
                )
                return
            repo = candidates[0]
            reasons = repo["reasons"]
        run.update(repository=repo, reasons=reasons)
        run.event("repository", repo["name"], detail=" · ".join(reasons))
        source = await asyncio.to_thread(self.catalog.source, repo, bool(selection))
        checkout = run.dir / "checkout"
        base = await asyncio.to_thread(prepare, source, checkout, ticket.version)
        run.update(base=base)
        names = files(checkout, "ls-tree", "-r", "--name-only", "-z", base)
        if any(private_file(n) for n in names):
            raise ValueError(
                "Revision includes a private configuration, database, or key file. Register a sanitized snapshot."
            )
        settings = self.catalog.settings()
        timeout = int(settings.get("worker_timeout", 600))
        run.status("Reading code")
        context = {"ticket": ticket.model_dump(), "project": repo["name"], "base": base}
        plan = await self.agent(run, checkout, "read-only", context, timeout)
        if ticket.kind == "frontend" and plan.kind != "frontend":
            raise ValueError("Reported frontend issue needs browser and unit evidence")
        save(run.dir / "tests/plan.json", plan.model_dump())
        frozen = (run.dir / "tests/plan.json").read_bytes()
        digest = hashlib.sha256(frozen).hexdigest()
        results = {
            "checks": [],
            "kind": plan.kind,
            "plan_sha256": digest,
            "assertion": plan.expected_result,
            "required": ["browser", "unit", "build"]
            if plan.browser
            else ["unit", "build"],
        }
        if plan.regression:
            results["required"].append("regression")
        save(run.dir / "results.json", results)

        async def phase(label, delta=b""):
            saved = (run.dir / "tests/plan.json").read_bytes()
            if hashlib.sha256(saved).hexdigest() != digest:
                raise ValueError("Saved verification plan changed")
            p = Plan.model_validate_json(saved)
            with tempfile.TemporaryDirectory(prefix="checks-", dir=run.dir) as tmp:
                project = Path(tmp) / "project"
                await asyncio.to_thread(prepare, checkout, project, base)
                if delta:
                    git(project, "apply", "--index", "--binary", "-", data=delta)
                c = Checks(run, label, project, settings, results)
                for i, cmd in enumerate(p.setup):
                    setup = await c.command(f"setup-{i + 1}", cmd, install=True)
                    if setup["outcome"] != "passed":
                        raise ValueError(f"Dependency setup failed. See {setup['log']}")
                if git(project, "diff", "--name-only"):
                    raise ValueError(
                        "Dependency setup changed tracked source before verification"
                    )
                rows = {}
                if p.browser:
                    rows["browser"] = await c.browser(p.browser)
                rows["unit"] = await c.command("unit", p.unit)
                if p.regression:
                    if not delta:
                        add_regression(project, p.regression)
                    rows["regression"] = await c.command(
                        "regression",
                        p.regression.command,
                        signature=p.regression.failure_text,
                    )
                if delta:
                    rows["build"] = await c.command("build", p.build)
                if git(project, "diff", "--name-only"):
                    raise ValueError("A check changed the source revision under test")
                return rows

        run.status("Reproducing")
        before = await phase("before")
        if before["unit"]["outcome"] == "blocked":
            raise ValueError(
                "Baseline unit suite could not execute. See " + before["unit"]["log"]
            )
        primary = before["browser" if plan.browser else "regression"]
        if primary["outcome"] == "passed":
            run.status(
                "Could not reproduce",
                "Original revision already satisfies the reported assertion",
            )
            return
        if primary["outcome"] != "failed" or (
            "regression" in before and before["regression"]["outcome"] != "failed"
        ):
            raise ValueError(
                "Baseline did not demonstrate the reported failure. Inspect the separate check evidence."
            )
        if plan.browser and before["unit"]["outcome"] == "passed":
            results["coverage_gap"] = (
                "Existing unit suite passed while the browser reproduced the reported issue."
            )
            save(run.dir / "results.json", results)
        if plan.regression:
            add_regression(checkout, plan.regression)
        feedback = {"plan": plan.model_dump(), "baseline": before}
        for attempt in (1, 2):
            run.status("Repairing", attempt=attempt)
            diagnosis = await self.agent(
                run, checkout, "workspace-write", context | feedback, timeout
            )
            delta, changed = collect_patch(run, checkout, base, plan, diagnosis)
            results.update(
                diagnosis=diagnosis.model_dump(),
                changed=changed,
                patch="patches/fix.patch",
                patch_sha256=hashlib.sha256(delta).hexdigest(),
            )
            save(run.dir / "results.json", results)
            run.status("Verifying", attempt=attempt)
            try:
                after = await phase(f"after-{attempt}", delta)
            except (ValueError, OSError, TimeoutError) as exc:
                after = {
                    "environment": {
                        "outcome": "blocked",
                        "detail": str(exc) or type(exc).__name__,
                    }
                }
                run.event(
                    "check",
                    "Verification environment blocked",
                    detail=after["environment"]["detail"],
                )
            passed = all(
                after.get(key, {}).get("outcome") == "passed"
                for key in results["required"]
            )
            results.setdefault("attempts", []).append(
                {
                    "attempt": attempt,
                    "diagnosis": diagnosis.model_dump(),
                    "patch_sha256": results["patch_sha256"],
                    "passed": passed,
                    "checks": after,
                }
            )
            save(run.dir / "results.json", results)
            if passed:
                run.status("Ready for engineer review")
                return
            feedback["previous_attempt"] = {
                "diagnosis": diagnosis.model_dump(),
                "verification": after,
            }
        run.status(
            "Verification failed",
            "Required checks still fail after the second repair attempt",
        )
