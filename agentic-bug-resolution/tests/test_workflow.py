import asyncio
import sys

import pytest

from backend.models import Command, Diagnosis, Plan, Registration, Regression, Ticket
from backend.repos import Catalog, git
from backend.store import Run, read
from backend.workflow import Investigator


@pytest.fixture
def target(tmp_path):
    root = tmp_path / "arithmetic"
    root.mkdir()
    git(root, "init", "-q")
    (root / "maths.py").write_text("def double(n):\n    return n\n")
    (root / "test_existing.py").write_text(
        "from maths import double\nassert double(0) == 0\n"
    )
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "base",
    )
    catalog = Catalog(tmp_path / "runs", tmp_path / "config.json")
    catalog.register(Registration(location=str(root), mappings=["MATH-"]))
    return catalog, root


@pytest.mark.parametrize(
    "mode,status,repairs",
    [
        ("fix", "Ready for engineer review", 1),
        ("retry", "Ready for engineer review", 2),
        ("twice", "Verification failed", 2),
        ("works", "Could not reproduce", 0),
        ("setup", "Blocked", 0),
        ("wrong_error", "Blocked", 0),
        ("alter_test", "Blocked", 1),
    ],
)
def test_gates_and_isolation(target, monkeypatch, mode, status, repairs):
    catalog, root = target
    (root / "maths.py").write_text("unsaved engineer work\n")
    (root / "local.db").write_bytes(b"engineer data")
    monkeypatch.setattr("backend.runner.sandbox_prefix", lambda area, install: [])
    ticket = Ticket(
        title="MATH-8 double gives wrong result", actual="Returns original value"
    )
    run = Run.create(catalog.root, ticket)
    calls = []
    regression = (
        "from maths import double\nassert double(3) == 6, 'DOUBLE_ASSERTION_6'\n"
    )
    if mode == "works":
        regression = regression.replace("== 6", "== 3")
    if mode == "wrong_error":
        regression = "import missing_setup_module\n" + regression

    def command(*argv):
        return Command(argv=[sys.executable, *argv])

    plan = Plan(
        kind="other",
        expected_result="double(3) is six",
        unit=command("test_existing.py"),
        build=command("-m", "py_compile", "maths.py"),
        regression=Regression(
            path="verify.py",
            content=regression,
            command=command("verify.py"),
            failure_text="AssertionError: DOUBLE_ASSERTION_6",
        ),
        setup=[command("-c", "raise SystemExit(1)")] if mode == "setup" else [],
    )

    async def agent(run, checkout, access, context, timeout):
        calls.append(access)
        if access == "read-only":
            assert (checkout / "maths.py").read_text().endswith("return n\n")
            assert not (checkout / "local.db").exists()
            return plan
        if mode == "alter_test":
            (checkout / "verify.py").write_text("pass")
        fixed = mode == "fix" or (mode == "retry" and len(calls) == 3)
        (checkout / "maths.py").write_text(
            "def double(n):\n    return " + ("2*n" if fixed else "n+1") + "\n"
        )
        return Diagnosis(
            file="maths.py",
            function="double",
            cause="Returns its input",
            change="Correct the result",
        )

    asyncio.run(Investigator(catalog, agent).investigate(run))
    assert run.meta["status"] == status, run.meta
    assert calls.count("workspace-write") == repairs
    assert (root / "maths.py").read_text() == "unsaved engineer work\n"
    assert (root / "local.db").read_bytes() == b"engineer data"
    if status == "Ready for engineer review":
        delta = (run.dir / "patches/fix.patch").read_text()
        assert (
            "diff --git a/verify.py b/verify.py" in delta and "new file mode" in delta
        )
        assert "maths.py" in delta
        checks = read(run.dir / "results.json")["checks"]
        assert checks[-1]["exit_code"] == 0
        assert any(
            c["phase"] == "before"
            and c["check"] == "regression"
            and c["outcome"] == "failed"
            for c in checks
        )


def test_selection_and_missing_version(target):
    catalog, root = target
    issue = Run.create(catalog.root, Ticket(title="Unrelated symptom"))
    worker = Investigator(catalog)
    asyncio.run(worker.investigate(issue))
    assert issue.meta["status"] == "Choose repository"
    issue = Run.create(catalog.root, Ticket(title="MATH-5", version="missing-tag"))
    asyncio.run(worker.investigate(issue))
    assert issue.meta["status"] == "Blocked" and "resolve" in issue.meta["reason"]


def test_ambiguous_match_requires_choice(target, tmp_path):
    catalog, root = target
    other = tmp_path / "other"
    git(tmp_path, "clone", "--no-local", str(root), str(other))
    catalog.register(Registration(location=str(other), mappings=["MATH-"]))
    run = Run.create(catalog.root, Ticket(title="MATH-42 wrong result"))
    asyncio.run(Investigator(catalog).investigate(run))
    assert run.meta["status"] == "Choose repository"
    assert len(run.meta["candidates"]) == 2


def test_unavailable_project_does_not_hide_an_accessible_match(target, tmp_path):
    catalog, root = target
    other = tmp_path / "removed"
    git(tmp_path, "clone", "--no-local", str(root), str(other))
    catalog.register(Registration(location=str(other)))
    other.rename(tmp_path / "moved")
    errors = []
    matches = catalog.match(
        Ticket(title="MATH-42"), lambda name, why: errors.append(name)
    )
    assert [repo["location"] for repo in matches] == [str(root)]
    assert errors == ["removed"]
