from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Ticket(Model):
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    steps: str = ""
    expected: str = ""
    actual: str = ""
    version: str = ""
    stack: str = ""
    repository: str = ""
    kind: Literal["auto", "frontend", "other"] = "auto"
    source: str = "manual"
    key: str = ""


class Registration(Model):
    location: str = Field(min_length=1)
    mappings: list[str] = []


class Import(Model):
    source: Literal["jira", "sharepoint", "bugzilla"]
    key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")


class Command(Model):
    argv: list[str] = Field(min_length=1, max_length=80)
    cwd: str = "."
    env: dict[str, str] = {}


class Server(Command):
    ready: str


class Action(Model):
    action: Literal["goto", "click", "fill", "select", "press", "wait"]
    selector: str = ""
    value: str = ""


class Browser(Model):
    servers: list[Server] = Field(min_length=1)
    steps: list[Action] = Field(min_length=1)
    selector: str = Field(min_length=1)
    property: Literal["text", "value", "count", "enabled", "visible"]
    expected: str
    reported: str

    @model_validator(mode="after")
    def distinct(self):
        if self.expected == self.reported:
            raise ValueError(
                "Browser observations must distinguish correct and reported behavior"
            )
        return self


class Regression(Model):
    path: str
    content: str = Field(min_length=1)
    command: Command
    failure_text: str = Field(min_length=4)


class Plan(Model):
    kind: Literal["frontend", "other"]
    expected_result: str = Field(min_length=1)
    setup: list[Command] = []
    unit: Command
    build: Command
    browser: Browser | None = None
    regression: Regression | None = None
    isolation_reason: str = ""

    @model_validator(mode="after")
    def checks(self):
        if self.kind == "frontend" and not self.browser:
            raise ValueError("Frontend investigation requires a real browser scenario")
        if not self.regression and (not self.browser or not self.isolation_reason):
            raise ValueError(
                "Provide a native regression test or explain why behavior is browser-only"
            )
        return self


class Diagnosis(Model):
    file: str = Field(min_length=1)
    function: str = Field(min_length=1)
    cause: str = Field(min_length=1)
    change: str = Field(min_length=1)
