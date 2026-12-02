"""Prepare the editable demo checkout without changing the distributed source template."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .mock_profile import MOCK, REVISION, TAG, WORKBENCH

FILES = (
    ".gitignore", "Makefile", "README.md", "backend/__init__.py", "backend/app.py",
    "backend/requirements-dev.txt", "backend/requirements.txt", "backend/seed.sql",
    "backend/store.py", "backend/tests/test_api.py", "frontend/index.html",
    "frontend/package-lock.json", "frontend/package.json", "frontend/public/console-mark.svg",
    "frontend/src/main.jsx", "frontend/src/styles.css", "frontend/vite.config.js",
)


def git(directory: Path, *args: str) -> str:
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    for role in ("AUTHOR", "COMMITTER"):
        env.update({f"GIT_{role}_NAME": "Demo", f"GIT_{role}_EMAIL": "demo@example.invalid",
                    f"GIT_{role}_DATE": "1704067200 +0000"})
    return subprocess.check_output(
        ["git", "-C", str(directory), "-c", "core.hooksPath=" + os.devnull, "-c", "core.autocrlf=false", *args],
        text=True, env=env).strip()


def prepare(template: Path, destination: Path) -> None:
    if destination.resolve() != destination:
        raise ValueError("The destination must not be a symlink.")
    if destination.exists():
        if (not (destination / ".git").is_dir()
                or git(destination, "rev-parse", "--show-toplevel") != str(destination)
                or git(destination, "rev-parse", "--verify", f"refs/tags/{TAG}^{{commit}}") != REVISION):
            raise ValueError("An unrelated checkout already exists at the destination. Nothing was changed.")
        return  # Keep the user's branches, index, and local work intact.
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix="prepare-") as temporary:
        checkout = Path(temporary) / "checkout"
        checkout.mkdir()
        for name in FILES:
            source = template / name
            if source.resolve() != source or not source.is_file():
                raise ValueError(f"The distributed template is missing a regular file: {name}")
            target = checkout / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            target.chmod(0o644)
        git(checkout, "init", "--quiet", "--template=", "--object-format=sha1", "--initial-branch=main")
        git(checkout, "add", "--", *FILES)
        git(checkout, "commit", "--quiet", "-m", "Service Request Console v1.2.0")
        if git(checkout, "rev-parse", "HEAD") != REVISION:
            raise ValueError("The template does not match the verified v1.2.0 baseline. Check the shared source files.")
        git(checkout, "tag", TAG)
        checkout.rename(destination)


if __name__ == "__main__":
    try:
        prepare(WORKBENCH.parent / "service-request-console", MOCK)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Could not prepare the demo checkout: {error}") from None
    print(f"Demo checkout: {MOCK}")
