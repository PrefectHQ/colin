"""Read-only SQLite queries for template data."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing
from pathlib import Path
from typing import ClassVar

from pydantic import Field, validate_call

from colin.compiler.cache import get_compile_context
from colin.models import Ref
from colin.providers.base import Provider
from colin.resources import Resource

SQLValue = str | int | float | None


def _authorize(
    action: int,
    argument: str | None,
    function: str | None,
    database: str | None,
    source: str | None,
) -> int:
    """Allow reads and expressions while denying writes, attachments and PRAGMAs."""
    if action == sqlite3.SQLITE_FUNCTION and function == "load_extension":
        return sqlite3.SQLITE_DENY
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


class SQLiteProvider(Provider):
    """Query an existing SQLite file without opening a writable connection."""

    namespace: ClassVar[str] = "sqlite"
    database: str
    """Database filename; relative paths use the process working directory."""
    max_rows: int = Field(default=1000, gt=0)
    """Maximum rows per result; larger results raise rather than truncate."""

    def _query(self, sql: str, parameters: dict[str, SQLValue]) -> str:
        path = Path(self.database).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"SQLite database not found: {path}")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            connection.set_authorizer(_authorize)
            with closing(connection.execute(sql, parameters)) as cursor:
                if cursor.description is None:
                    raise ValueError("SQLite queries must return rows")
                columns = [column[0] for column in cursor.description]
                rows = cursor.fetchmany(self.max_rows + 1)
                if len(rows) > self.max_rows:
                    raise ValueError(
                        f"SQLite result exceeds max_rows={self.max_rows}; narrow the query"
                    )
        # Parallel arrays preserve duplicate column labels. BLOBs require an explicit
        # SQL conversion (e.g. hex(data)); non-finite numbers are not JSON values.
        return json.dumps({"columns": columns, "rows": rows}, ensure_ascii=False, allow_nan=False)

    @validate_call
    async def query(
        self, sql: str, parameters: dict[str, SQLValue] | None = None, watch: bool = False
    ) -> Resource:
        """Run one read-only query and return JSON columns/rows.

        Args:
            sql: A SELECT, VALUES or read-only CTE statement.
            parameters: Named SQLite bindings, referenced as :name in SQL.
            watch: Track the query result for dependency checks.

        Returns:
            A JSON resource; use .content or wrap with ref() in templates.
        """
        bindings = dict(parameters or {})
        content = await asyncio.to_thread(self._query, sql, bindings)
        ref = Ref(
            provider=self.namespace,
            connection=self._connection,
            method="query",
            args={"sql": sql, "parameters": bindings},
        )
        resource = Resource(content, ref)
        if watch and (context := get_compile_context()):
            context.track(ref, resource.version)
        return resource

    @validate_call
    async def get_schema(self, table: str | None = None, watch: bool = False) -> Resource:
        """Read table/view definitions, optionally for one name.

        Args:
            table: Exact table/view name; None lists all user definitions.
            watch: Track schema changes for dependency checks.

        Returns:
            A JSON resource containing name, type and CREATE statement columns.
        """
        sql = (
            "SELECT name, type, sql FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT GLOB 'sqlite_*'"
        )
        if table is not None:
            sql += " AND name = :table"
        return await self.query(sql + " ORDER BY name", {"table": table}, watch=watch)

    def get_functions(self) -> dict[str, Callable[..., Awaitable[object]]]:
        return {"query": self.query, "schema": self.get_schema}
