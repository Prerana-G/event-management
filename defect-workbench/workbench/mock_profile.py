"""Public, reproducible demo baseline; independent of the enclosing GitHub branch."""

from pathlib import Path

WORKBENCH = Path(__file__).resolve().parents[1]
MOCK = WORKBENCH / ".local" / "demo" / "service-request-console"
TAG = "v1.2.0"
REVISION = "f36865a0324312bd204019fd2a1bbb1f9bdc3d43"
