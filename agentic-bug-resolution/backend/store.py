import json
import os
import re
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path


def now():
    return datetime.now(UTC).isoformat()


def scrub(value):
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if not isinstance(value, str):
        return value
    for key, secret in os.environ.items():
        if len(secret) >= 6 and re.search(
            r"TOKEN|PASSWORD|SECRET|API_KEY", key, re.IGNORECASE
        ):
            value = value.replace(secret, "[redacted]")
    value = re.sub(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
        "[redacted private key]",
        value,
        flags=re.DOTALL,
    )
    value = re.sub(
        r"(?i)(authorization[\x22\x27]?\s*[:=]\s*[\x22\x27]?(?:Bearer|Basic))\s+[^\s\x22\x27,}]+",
        r"\1 [redacted]",
        value,
    )
    value = re.sub(r"(?i)(https?://)[^/@\s]+:[^/@\s]+@", r"\1[redacted]@", value)
    value = re.sub(
        r"(?i)((?:authorization|password|api[_-]?key|access[_-]?token)\s*[:=]\s*)[^\s,}]+",
        r"\1[redacted]",
        value,
    )
    return re.sub(
        r"\b(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{12,}", "[redacted]", value
    )


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            os.unlink(f.name)
            raise
    os.replace(f.name, path)


def save(path, value):
    atomic(path, json.dumps(scrub(value), indent=2, ensure_ascii=False).encode())


def read(path):
    return json.loads(path.read_text())


def inside(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or Path(relative).is_absolute():
        raise ValueError("Path must stay inside its workspace")
    return path


class Run:
    def __init__(self, root, run_id):
        if uuid.UUID(run_id).hex != run_id:
            raise ValueError("Invalid run identifier")
        self.dir = root / run_id
        self.id = run_id

    @classmethod
    def create(cls, root, ticket):
        run = cls(root, uuid.uuid4().hex)
        run.dir.mkdir(parents=True, mode=0o700)
        save(run.dir / "ticket.json", ticket.model_dump())
        save(
            run.dir / "metadata.json",
            {"id": run.id, "created": now(), "status": "Inbox"},
        )
        run.event("intake", "Ticket added to inbox")
        return run

    @property
    def meta(self):
        return read(self.dir / "metadata.json")

    def event(self, stage, message, **data):
        row = scrub(dict(time=now(), stage=stage, message=message, **data))
        with (self.dir / "events.jsonl").open("a") as f:
            f.write(json.dumps(row) + "\n")
            f.flush()

    def repair_event_tail(self):
        path = self.dir / "events.jsonl"
        if path.exists():
            with path.open("rb+") as f:
                end = f.seek(0, 2)
                if end:
                    f.seek(end - 1)
                    if f.read(1) != b"\n":
                        f.seek(0)
                        f.truncate(f.read().rfind(b"\n") + 1)

    def update(self, **fields):
        save(self.dir / "metadata.json", self.meta | fields | {"updated": now()})

    def status(self, name, reason="", **fields):
        self.event("status", name, detail=reason)
        self.update(status=name, reason=reason, **fields)

    def detail(self):
        return self.meta | {
            "ticket": read(self.dir / "ticket.json"),
            "result": read(self.dir / "results.json")
            if (self.dir / "results.json").exists()
            else {},
        }
