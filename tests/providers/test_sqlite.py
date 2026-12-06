"""SQLite provider queries, read-only enforcement and compiled dependencies."""

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from colin.api.compile import compile_project
from colin.providers.sqlite import SQLiteProvider


@pytest.fixture
def database(tmp_path: Path) -> Path:
    path = tmp_path / "data #1.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE items (id INTEGER, name TEXT)")
        connection.executemany("INSERT INTO items VALUES (?, ?)", [(1, "café"), (2, "tea")])
    return path


async def test_bound_query_and_replay(database: Path) -> None:
    provider = SQLiteProvider.from_config("reports", {"database": str(database)})
    parameters = {"name": "café"}
    result = await provider.query("SELECT id, name FROM items WHERE name = :name", parameters)
    parameters["name"] = "different"
    assert json.loads(result.content) == {"columns": ["id", "name"], "rows": [[1, "café"]]}
    assert result.ref().connection == "reports"
    assert result.ref().args["parameters"] == {"name": "café"}
    assert await provider.get_ref_version(result.ref()) == result.version


async def test_duplicate_columns_and_empty_results(database: Path) -> None:
    provider = SQLiteProvider(database=str(database))
    duplicate = await provider.query("SELECT id, id FROM items ORDER BY id")
    assert json.loads(duplicate.content) == {"columns": ["id", "id"], "rows": [[1, 1], [2, 2]]}
    empty = await provider.query("SELECT name FROM items WHERE 0")
    assert json.loads(empty.content) == {"columns": ["name"], "rows": []}


async def test_schema_filters_names_without_interpolation(database: Path) -> None:
    provider = SQLiteProvider(database=str(database))
    result = json.loads((await provider.get_schema("items")).content)
    assert result["columns"] == ["name", "type", "sql"]
    assert result["rows"] == [["items", "table", "CREATE TABLE items (id INTEGER, name TEXT)"]]
    assert json.loads((await provider.get_schema("items' OR 1=1 --")).content)["rows"] == []


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO items VALUES (3, 'no')",
        "UPDATE items SET name = 'no'",
        "DELETE FROM items",
        "CREATE TABLE unwanted (id)",
        "DROP TABLE items",
        "PRAGMA user_version=1",
        "PRAGMA query_only=OFF",
        "CREATE TEMP TABLE unwanted (id)",
        "WITH x AS (SELECT 1) DELETE FROM items RETURNING id",
    ],
)
async def test_writes_are_denied(database: Path, sql: str) -> None:
    provider = SQLiteProvider(database=str(database))
    with pytest.raises(sqlite3.DatabaseError):
        await provider.query(sql)
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM items").fetchone() == (2,)


async def test_attach_cannot_create_another_database(database: Path, tmp_path: Path) -> None:
    other = tmp_path / "unwanted.sqlite"
    with pytest.raises(sqlite3.DatabaseError):
        await SQLiteProvider(database=str(database)).query(
            "ATTACH DATABASE :path AS other", {"path": str(other)}
        )
    assert not other.exists()


async def test_missing_database_is_not_created(tmp_path: Path) -> None:
    path = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        await SQLiteProvider(database=str(path)).query("SELECT 1")
    assert not path.exists()


async def test_max_rows_rejects_truncation(database: Path) -> None:
    with pytest.raises(ValueError, match="max_rows=1"):
        await SQLiteProvider(database=str(database), max_rows=1).query("SELECT * FROM items")
    with pytest.raises(ValidationError):
        SQLiteProvider(database=str(database), max_rows=0)


async def test_read_only_cte_and_concurrent_queries(database: Path) -> None:
    provider = SQLiteProvider(database=str(database))
    results = await asyncio.gather(
        *[provider.query("WITH x AS (SELECT :n AS n) SELECT n FROM x", {"n": n}) for n in range(3)]
    )
    assert [json.loads(result.content)["rows"] for result in results] == [[[0]], [[1]], [[2]]]


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize("tracking", ["ref", "watch"])
async def test_compile_tracks_query_and_rebuilds_when_rows_change(
    database: Path, tmp_path: Path, named: bool, tracking: str
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "colin.toml").write_text(
        '[project]\nname="sqlite-test"\n[[providers.sqlite]]\n'
        + ('name="reports"\n' if named else "")
        + "database="
        + json.dumps(str(database))
    )
    (project / "models").mkdir()
    namespace = "colin.sqlite.reports" if named else "colin.sqlite"
    call = namespace + '.query("SELECT name FROM items ORDER BY id"'
    expression = "ref(" + call + "))" if tracking == "ref" else call + ", watch=True)"
    (project / "models" / "report.md").write_text(
        "{{ " + expression + ".content }}{{ " + namespace + '.schema("items").content }}'
    )
    first = await compile_project(project)
    assert len(first.compiled) == 1
    assert "café" in (project / "output" / "report.md").read_text()
    assert not (await compile_project(project)).compiled
    with sqlite3.connect(database) as connection:
        connection.execute("INSERT INTO items VALUES (3, 'new')")
    assert len((await compile_project(project)).compiled) == 1
    assert "new" in (project / "output" / "report.md").read_text()


async def test_schema_lists_views_and_names_with_similar_prefix(database: Path) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE sqlitex (id)")
        connection.execute("CREATE VIEW names AS SELECT name FROM items")
    rows = json.loads((await SQLiteProvider(database=str(database)).get_schema()).content)["rows"]
    assert [(row[0], row[1]) for row in rows] == [
        ("items", "table"),
        ("names", "view"),
        ("sqlitex", "table"),
    ]


async def test_binary_results_require_explicit_conversion(database: Path) -> None:
    provider = SQLiteProvider(database=str(database))
    with pytest.raises(TypeError):
        await provider.query("SELECT x'FF' AS data")
    assert json.loads((await provider.query("SELECT hex(x'FF') AS data")).content)["rows"] == [
        ["FF"]
    ]


async def test_non_finite_results_are_rejected(database: Path) -> None:
    with pytest.raises(ValueError, match="JSON"):
        await SQLiteProvider(database=str(database)).query("SELECT 1e999")
