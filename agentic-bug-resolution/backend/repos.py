import hashlib
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .store import read, save


def git(cwd, *args, check=True, data=None):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    result = subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "protocol.ext.allow=never",
            *args,
        ],
        cwd=cwd,
        input=data,
        capture_output=True,
        timeout=180,
        env=env,
    )
    if check and result.returncode:
        raise ValueError(
            result.stderr.decode(errors="replace")[-1500:] or "Git operation failed"
        )
    return result.stdout


def normalize(location):
    u = urlsplit(location)
    if u.scheme:
        if (
            u.scheme not in {"https", "ssh"}
            or not u.hostname
            or u.password
            or u.query
            or u.fragment
            or (u.scheme == "https" and u.username)
        ):
            raise ValueError("Use a credential-free HTTPS or SSH repository URL")
        return location.rstrip("/")
    if re.fullmatch(r"git@[\w.-]+:[\w./-]+", location):
        return location
    p = Path(location).expanduser().resolve(strict=True)
    if not (p / ".git").exists():
        raise ValueError("Select the root of a local Git checkout")
    return str(p)


class Catalog:
    def __init__(self, root, config):
        self.root, self.config = root, config

    def settings(self):
        return read(self.config) if self.config.exists() else {}

    def register(self, item, workspace=False):
        config = self.settings()
        if workspace:
            path = Path(item.location).expanduser().resolve(strict=True)
            if not path.is_dir():
                raise ValueError("Select a directory")
            values = config.setdefault("workspaces", [])
            if str(path) not in values:
                values.append(str(path))
        else:
            location = normalize(item.location)
            values = [
                r for r in config.get("repositories", []) if r["location"] != location
            ]
            config["repositories"] = values + [
                {"location": location, "mappings": item.mappings}
            ]
        save(self.config, config)

    def entries(self):
        config = self.settings()
        by_location = {}
        for folder in config.get("workspaces", []):
            base = Path(folder).expanduser()
            if not base.is_dir():
                continue
            for here, dirs, _ in os.walk(base):
                path = Path(here)
                if (path / ".git").exists():
                    by_location[str(path.resolve())] = []
                    dirs.clear()
                else:
                    dirs[:] = [
                        d
                        for d in dirs
                        if not d.startswith(".")
                        and d not in {"node_modules", "runs", "dist"}
                        and len(path.relative_to(base).parts) < 3
                    ]
        for entry in config.get("repositories", []):
            by_location[entry["location"]] = entry.get("mappings", [])
        return [
            {
                "id": hashlib.sha256(loc.encode()).hexdigest()[:20],
                "location": loc,
                "name": re.split(r"[/:]", loc)[-1].removesuffix(".git"),
                "mappings": mappings,
            }
            for loc, mappings in by_location.items()
        ]

    def source(self, repo, refresh=True):
        location = normalize(repo["location"])
        if location.startswith("/"):
            return Path(location)
        cache = self.root / ".mirrors" / repo["id"]
        cache.parent.mkdir(parents=True, exist_ok=True)
        if not cache.exists():
            git(cache.parent, "clone", "--mirror", "--", location, str(cache))
        elif refresh:
            git(cache, "fetch", "--prune", "origin")
        return cache

    def match(self, ticket, on_unavailable=None):
        report = " ".join(str(v) for v in ticket.model_dump().values()).casefold()
        candidates = []
        for repo in self.entries():
            reasons = []
            if ticket.repository and ticket.repository in (
                repo["location"],
                repo["name"],
                repo["id"],
            ):
                reasons.append("Repository specified in report")
            if (
                repo["name"].casefold() in report
                or repo["location"].casefold() in report
            ):
                reasons.append("Repository name or link in report")
            for mapping in repo["mappings"]:
                if mapping and mapping.casefold() in report:
                    reasons.append("Tracker or application mapping: " + mapping)
            try:
                source = self.source(repo)
                tree = git(source, "ls-tree", "-r", "--name-only", "HEAD")
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                if on_unavailable:
                    on_unavailable(repo["name"], str(exc))
                if reasons:
                    candidates.append(repo | {"reasons": reasons})
                continue
            origin = (
                git(source, "remote", "get-url", "origin", check=False).decode().strip()
            )
            if origin:
                slug = re.sub(r"^.*?[:/]([^/:]+/[^/]+?)(?:\.git)?$", r"\1", origin)
                if "/" in slug and slug.casefold() in report:
                    reasons.append("Git origin matches repository link")
            names = tree.decode(errors="replace").splitlines()
            for name in names:
                leaf = Path(name).name
                if name.casefold() in report or (
                    len(leaf) > 5 and leaf.casefold() in report
                ):
                    reasons.append("Reported source path: " + name)
                if leaf in {"package.json", "pyproject.toml", "Cargo.toml"}:
                    manifest = git(source, "show", "HEAD:" + name).decode(
                        errors="replace"
                    )
                    for package in re.findall(
                        r'(?:^name\s*=\s*|"name"\s*:\s*)"([^"]+)"',
                        manifest,
                        re.MULTILINE,
                    ):
                        if package.casefold() in report:
                            reasons.append("Package: " + package)
                stem = Path(name).stem
                if (
                    len(stem) >= 4
                    and re.search(r"\b" + re.escape(stem.casefold()) + r"\b", report)
                    and stem.lower()
                    not in {"index", "main", "readme", "test", "package"}
                ):
                    reasons.append("Component: " + name)
            phrases = [
                ticket.actual,
                *re.findall(r'["`“]([^"`”\n]{8,180})["`”]', report),
            ]
            for phrase in phrases[:8]:
                if 8 <= len(phrase.strip()) <= 180 and git(
                    source,
                    "grep",
                    "-I",
                    "-i",
                    "-F",
                    "-l",
                    "-e",
                    phrase.strip(),
                    "HEAD",
                    check=False,
                ):
                    reasons.append("Reported text occurs in source: " + phrase.strip())
            if reasons:
                candidates.append(repo | {"reasons": list(dict.fromkeys(reasons))[:12]})
        return candidates


def prepare(source, checkout, version):
    git(
        checkout.parent,
        "clone",
        "--no-local",
        "--no-checkout",
        "--",
        str(source),
        str(checkout),
    )
    refs = ["HEAD"] if not version else [version, "origin/" + version, "v" + version]
    for ref in refs:
        if not re.fullmatch(r"[\w./+-]+", ref) or ref.startswith("-"):
            continue
        commit = (
            git(
                checkout,
                "rev-parse",
                "--verify",
                "--end-of-options",
                ref + "^{commit}",
                check=False,
            )
            .decode()
            .strip()
        )
        if re.fullmatch("[0-9a-f]{40,64}", commit):
            break
    else:
        raise ValueError(
            "Cannot resolve the reported branch, tag, or version: " + version
        )
    git(checkout, "checkout", "--detach", commit)
    git(checkout, "remote", "remove", "origin")
    return commit


def patch(checkout, base):
    # The index belongs solely to the detached repair clone. Include staged and new files.
    git(checkout, "add", "-A", "--", ".")
    return git(
        checkout,
        "diff",
        "--cached",
        "--binary",
        "--full-index",
        "--no-ext-diff",
        base,
        "--",
    )
