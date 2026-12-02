"""Reconstruct a verified patch from pinned originals and the reviewed candidate."""

import hashlib
import difflib
import os
import subprocess
from pathlib import Path

from .mock_profile import REVISION

STORE = "backend/store.py"
SOURCE_FILES = ("backend/app.py", STORE, "frontend/src/main.jsx", "frontend/src/styles.css",
                "frontend/index.html", "frontend/public/console-mark.svg")


class ApplyError(Exception):
    """Actionable message for the local operator."""


def _git(repo: Path, *args: str, data: bytes | None = None, applying: bool = False, ok=(0,)) -> bytes:
    # Do not inherit GIT_DIR, alternative index, inline config, external filters or a pager.
    env = {"PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "--no-optional-locks", "--no-replace-objects",
             "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
             "-c", "core.autocrlf=false", "-c", "apply.ignoreWhitespace=no", *args], env=env, input=data or b"",
            capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise ApplyError("Git could not finish. Inspect the local checkout before trying again.") from None
    if result.returncode not in ok:
        if applying:
            paths = [p for p in SOURCE_FILES if p.encode() in result.stderr]
            raise ApplyError("The patch cannot be applied cleanly to " + ", ".join(paths or ["the affected files"])
                             + ". Inspect the local files before retrying.")
        raise ApplyError("The configured repository or its verified baseline could not be read.")
    return result.stdout


def inspect_target(repo: Path) -> dict[str, str]:
    root = repo.resolve()
    if Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\n"))) != root:
        raise ApplyError("The configured path is not the root of its Git checkout.")
    branch = os.fsdecode(_git(root, "branch", "--show-current").rstrip(b"\n"))
    return {"repo": str(root), "branch": branch or "(detached HEAD)",
            "revision": _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()}


def _git_dir(repo, flag):
    return Path(os.fsdecode(_git(repo, "rev-parse", "--path-format=absolute", flag).rstrip(b"\n"))).resolve()


def _operation(repo):
    directory = _git_dir(repo, "--git-dir")
    return any((directory / name).exists() for name in (
        "rebase-apply", "rebase-merge", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
        "sequencer", "BISECT_START", "index.lock"))


def _switch_blocker(repo):
    if _operation(repo):
        return "Finish the Git operation in the current checkout before switching branches."
    if _git(repo, "config", "--get-regexp", r"^filter\..*\.(smudge|clean|process)$", ok=(0, 1)):
        return "Switch this checkout manually: it uses a repository-configured Git content filter."
    if any(entry and entry[:1] != b"H" for entry in _git(repo, "ls-files", "-v", "-z").split(b"\0")):
        return "Switch this checkout manually: the index contains hidden or nonstandard entries."
    if _git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=none"):
        return "The current checkout has local changes. Commit, stash, or move them yourself before switching branches."
    return ""


def _worktrees(repo):
    trees = {}
    for record in _git(repo, "worktree", "list", "--porcelain", "-z").split(b"\0\0"):
        fields = dict(os.fsdecode(field).partition(" ")[::2] for field in record.split(b"\0") if field)
        if "branch" in fields:
            trees.setdefault(fields["branch"], []).append(fields)
    return trees


def inspect_branches(repo: Path, *, attempt: Path | None = None) -> dict:
    """Read local refs and Git's worktree registrations; no checkout or ref changes."""
    repo = repo.resolve()
    current = inspect_target(repo)
    active_branch = current["branch"] if current["branch"] != "(detached HEAD)" else None
    common = _git_dir(repo, "--git-common-dir")
    trees = _worktrees(repo)
    paths = _checked_patch(repo, attempt)[1] if attempt is not None else None
    base_tree = _git(repo, "ls-tree", "-z", REVISION, "--", *paths) if paths else None
    equivalent = {REVISION: True}
    branches = []
    switch_blocker = None
    for entry in _git(repo, "for-each-ref", "--sort=refname", "--format=%(refname)%00%(objectname)", "refs/heads/").splitlines():
        ref, sha = os.fsdecode(entry).split("\0")
        branch = ref.removeprefix("refs/heads/")
        locations = trees.get(ref, [])
        dest = Path(locations[0]["worktree"]) if locations else repo
        mode = ("current" if branch == active_branch else "linked") if locations else "switch"
        reason = ""
        if branch.startswith("-") or branch in ("@", "HEAD"):
            reason = "Git cannot safely switch to this branch name."
        elif len(locations) > 1:
            reason = "This branch is checked out in more than one worktree."
        elif locations and ("prunable" in locations[0] or "locked" in locations[0] or
                            not dest.is_absolute() or dest.resolve() != dest or not dest.is_dir()):
            reason = "The worktree for this branch is locked or unavailable."
        elif locations:
            try:
                if (not os.access(dest, os.W_OK) or _git_dir(dest, "--git-common-dir") != common or
                        inspect_target(dest) != {"repo": str(dest), "branch": branch, "revision": sha}):
                    reason = "The registered worktree does not match this branch."
                elif _operation(dest):
                    reason = "Finish the Git operation in this checkout before applying."
            except (ApplyError, OSError):
                reason = "The worktree for this branch is unavailable."
        else:
            if switch_blocker is None:
                switch_blocker = _switch_blocker(repo)
            reason = switch_blocker
        if paths and not reason:
            if sha not in equivalent:
                equivalent[sha] = _git(repo, "ls-tree", "-z", sha, "--", *paths) == base_tree
            if not equivalent[sha]:
                reason = "Files changed by the fix differ from the verified baseline on this branch."
        identity = (str(repo), current["branch"], current["revision"], str(common), str(dest), branch, sha, mode)
        token = hashlib.sha256(b"\0".join(os.fsencode(v) for v in identity)).hexdigest()
        branches.append(dict(repo=str(dest), branch=branch, revision=sha, mode=mode, reason=reason, targetToken=token))
    return {"repo": str(repo), "currentBranch": active_branch, "branches": branches}


def _evidence(attempt: Path, relative: str) -> bytes:
    path = attempt / relative
    if (attempt.is_symlink() or path.resolve() != attempt.resolve() / relative
            or not path.is_file() or path.stat().st_size > 256_000):
        raise ApplyError("The verified repair evidence is missing or has changed. Verify a fresh fix.")
    return path.read_bytes()


def _changes(repo: Path, checkout: Path):
    chunks, paths = [], []
    for name in SOURCE_FILES:
        original = _git(repo, "cat-file", "blob", f"{REVISION}:{name}")
        proposed = _evidence(checkout, name)
        if original == proposed:
            continue
        if (not proposed or not proposed.endswith(b"\n") or b"\0" in proposed
                or not original.endswith(b"\n")):
            raise ApplyError("The proposed edits must be nonempty text files with a final newline.")
        paths.append(name)
        chunks.extend(difflib.diff_bytes(difflib.unified_diff, original.splitlines(True), proposed.splitlines(True),
                                         fromfile=b"a/" + name.encode(), tofile=b"b/" + name.encode()))
    data = b"".join(chunks)
    if not data or len(data) > 256_000:
        raise ApplyError("There is no bounded source patch to review.")
    return data, paths


def make_patch(repo: Path, checkout: Path) -> bytes:
    return _changes(repo, checkout)[0]


def _checked_patch(repo: Path, attempt: Path):
    reviewed = _evidence(attempt, "patch.diff")
    patch, paths = _changes(repo, attempt / "checkout")
    if reviewed != patch:
        raise ApplyError("The diff no longer matches the verified candidate. Verify a fresh fix.")
    return patch, paths


def verified_digest(repo: Path, attempt: Path) -> str:
    return hashlib.sha256(_checked_patch(repo, attempt)[0]).hexdigest()


def _check_attrs(root, paths, *, revision=None):
    source = [f"--source={revision}"] if revision else []
    for line in _git(root, "check-attr", *source, "filter", "working-tree-encoding", "ident", "--", *paths).splitlines():
        if line.rsplit(b": ", 1)[-1] not in (b"unspecified", b"unset"):
            raise ApplyError("A Git content filter affects the patch files. Nothing was applied.")


def _check_checkout(root: Path, paths: list[str], patch: bytes):
    for name in paths:
        path = root / name
        if path.resolve() != root / name or not path.is_file() or path.stat().st_nlink != 1:
            raise ApplyError(f"{name} is not at its expected location. Nothing was applied.")
    staged = _git(root, "diff", "--cached", "--no-ext-diff", "--no-textconv", "--name-only", "-z",
                  "HEAD", "--", *paths).split(b"\0")
    for name in paths:
        if name.encode() in staged:
            raise ApplyError(f"{name} has staged changes. Nothing was applied.")
        if _git(root, "ls-files", "-v", "-z", "--", name) != b"H " + name.encode() + b"\0":
            raise ApplyError(f"{name} is not visible as a normal tracked file. Nothing was applied.")
    _check_attrs(root, paths)
    # Plain git apply changes the working tree only. Its default semantics check every
    # hunk before writing any file; deliberately never use --reject, --3way or --index.
    _git(root, "apply", "--check", "--whitespace=nowarn", "-", data=patch, applying=True)


def _switch(repo: Path, ref: str, *, detach=False):
    try:
        _git(repo, "switch", "--no-guess", "--no-recurse-submodules", "--no-overwrite-ignore",
             *(["--detach"] if detach else []), "--", ref)
    except ApplyError:
        raise ApplyError("Git could not safely switch branches. Check for protected local files or another active checkout.") from None


def apply_verified(repo: Path, attempt: Path, baseline: str, digest: str, target: dict) -> None:
    repo = repo.resolve()
    if baseline not in (REVISION, REVISION[:12]):
        raise ApplyError("The patch was not verified against the configured baseline.")
    patch, paths = _checked_patch(repo, attempt)
    if hashlib.sha256(patch).hexdigest() != digest:
        raise ApplyError("The reviewed diff changed. Verify a fresh fix before applying.")
    original = inspect_target(repo)
    common = _git_dir(repo, "--git-common-dir")
    actual = next((b for b in inspect_branches(repo)["branches"] if b["branch"] == target.get("branch")), None)
    if not actual or any(actual[k] != target.get(k) for k in ("repo", "branch", "revision", "mode", "targetToken")):
        raise ApplyError("The selected checkout, branch or revision changed. Refresh the target before applying.")
    if actual["reason"]:
        raise ApplyError(actual["reason"])
    sha = actual["revision"]
    if sha != REVISION and _git(repo, "ls-tree", "-z", sha, "--", *paths) != _git(repo, "ls-tree", "-z", REVISION, "--", *paths):
        raise ApplyError("Files changed by the fix differ from the verified baseline on this branch. Nothing was applied.")
    root = Path(actual["repo"])  # Git supplied this; no caller-supplied path is used.
    expected = {k: actual[k] for k in ("repo", "branch", "revision")}

    def confirm_destination():
        if root.resolve() != root or _git_dir(root, "--git-common-dir") != common or inspect_target(root) != expected or _operation(root):
            raise ApplyError("The destination changed. Refresh the target before applying.")

    switched = actual["mode"] == "switch"
    if switched:
        if inspect_target(repo) != original or _switch_blocker(repo):
            raise ApplyError("The current checkout changed. Refresh the target before applying.")
        _check_attrs(repo, paths, revision=sha)
        _switch(repo, actual["branch"])
    try:
        confirm_destination()
        _check_checkout(root, paths, patch)
        confirm_destination()
        _git(root, "apply", "--whitespace=nowarn", "-", data=patch, applying=True)
    except ApplyError as failed:
        if switched:
            try:
                # Never switch back over an engineer's concurrent checkout changes.
                confirm_destination()
                if _switch_blocker(repo):
                    raise ApplyError("The checkout is no longer clean.")
                detached = original["branch"] == "(detached HEAD)"
                if not detached and _git(repo, "rev-parse", "--verify", "refs/heads/" + original["branch"]).decode().strip() != original["revision"]:
                    raise ApplyError("The original branch moved.")
                _switch(repo, original["revision"] if detached else original["branch"], detach=detached)
            except ApplyError:
                raise ApplyError(f"{failed} The original checkout could not safely be restored; inspect Git status.") from None
        raise
