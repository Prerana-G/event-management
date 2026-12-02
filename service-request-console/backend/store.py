import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional

from pydantic import BaseModel


class ServiceRequest(BaseModel):
    id: str
    title: str
    team: str
    owner: str
    status: str
    priority: str


class FilterOptions(BaseModel):
    teams: list[str]
    owners: list[str]
    statuses: list[str]


class RequestStore:
    def __init__(self, path: Path):
        self.path = path
        seed = Path(__file__).with_name("seed.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(seed)

    def filter_options(self) -> FilterOptions:
        with closing(sqlite3.connect(self.path)) as connection:
            return FilterOptions(
                teams=[row[0] for row in connection.execute(
                    "SELECT DISTINCT team FROM requests ORDER BY team"
                )],
                owners=[row[0] for row in connection.execute(
                    "SELECT DISTINCT owner FROM requests ORDER BY owner"
                )],
                statuses=["Open", "In progress", "Closed"],
            )

    def find(
        self, team: Optional[str], owner: Optional[str], status: Optional[str]
    ) -> list[ServiceRequest]:
        filters = {}
        if team:
            filters["team"] = team
        elif owner:
            filters["owner"] = owner
        if status:
            filters["status"] = status

        query = "SELECT id, title, team, owner, status, priority FROM requests"
        if filters:
            query += " WHERE " + " AND ".join(f"{key} = :{key}" for key in filters)
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(query + " ORDER BY id DESC", filters)
            return [ServiceRequest(**dict(row)) for row in rows]
