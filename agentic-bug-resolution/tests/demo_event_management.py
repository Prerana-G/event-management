"""Create a disposable Nightlist repository and submit a functional bug to a local workbench."""

import argparse
import io
import json
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path


def submit(path, data):
    req = urllib.request.Request(
        "http://127.0.0.1:8000/api/" + path,
        data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="Local event-management repository")
    parser.add_argument("--ref", default="origin/main")
    args = parser.parse_args()
    archive = subprocess.check_output(
        ["git", "-C", str(args.target), "archive", args.ref]
    )
    fixture = Path(tempfile.mkdtemp(prefix="abr-demo-")) / "nightlist-fixture"
    fixture.mkdir()
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        members = [
            m
            for m in tar.getmembers()
            if m.name.split("/")[0] != "agentic-bug-resolution"
        ]
        tar.extractall(fixture, members=members, filter="data")
    source = fixture / "shared/booking.js"
    original = source.read_text()
    expression = "const total = priceCents * quantity;"
    if original.count(expression) != 1:
        raise SystemExit(
            "The demo expects the Nightlist integer-cents calculation in this revision."
        )
    source.write_text(original.replace(expression, "const total = priceCents;"))
    for argv in [
        ["init", "-q", "-b", "demo"],
        ["add", "."],
        [
            "-c",
            "user.name=Test Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "Disposable catalog snapshot",
        ],
    ]:
        subprocess.run(["git", "-C", str(fixture), *argv], check=True)
    catalog = submit("catalog/repositories", {"location": str(fixture)})
    repo = next(
        r for r in catalog["repositories"] if r["location"] == str(fixture.resolve())
    )
    run = submit(
        "runs",
        {
            "title": "Nightlist shows the single-ticket price for two tickets",
            "kind": "frontend",
            "steps": "Open Neon After Hours, increase ticket quantity once, and inspect the booking dialog total.",
            "expected": "Two tickets at $45.00 each should show $90.00.",
            "actual": "The total stays at $45.00.",
        },
    )
    print("Disposable checkout:", fixture)
    print("Review:", "http://127.0.0.1:5173/#run/" + run["id"])
    print("If asked to select a repository, choose", repo["location"])
    submit("runs/" + run["id"] + "/investigate", {})


if __name__ == "__main__":
    main()
