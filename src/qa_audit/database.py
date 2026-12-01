"""The three database operations the pipeline needs for test data hygiene: count, delete, search.

SQLite only for now. Another engine needs the same three functions and nothing else.
"""
import re
import sqlite3
from contextlib import closing
from pathlib import Path

_IDENTIFIER = re.compile(r"^\w+$")


def _tables(db: sqlite3.Connection) -> list[str]:
    rows = db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    return [row[0] for row in rows]


def _read_only(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)


def snapshot(db_path: Path) -> dict[str, int]:
    """Row count of every table."""
    with closing(_read_only(db_path)) as db:
        return {table: db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] for table in _tables(db)}


def delete_tagged(db_path: Path, rules: list[dict], tag: str) -> list[dict]:
    """Delete the rows of each declared table whose marker column contains the run tag."""
    deleted = []
    with closing(sqlite3.connect(db_path)) as db, db:
        for rule in rules:
            table, column = rule["table"], rule["marker_column"]
            if not _IDENTIFIER.match(table) or not _IDENTIFIER.match(column):
                raise ValueError(f"invalid table or column name in the cleanup rule {rule}")
            cursor = db.execute(f'DELETE FROM "{table}" WHERE "{column}" LIKE ?', (f"%{tag}%",))
            deleted.append({"table": table, "marker_column": column, "deleted": cursor.rowcount})
    return deleted


def find_tagged(db_path: Path, tag: str) -> dict[str, int]:
    """Rows containing the run tag in any column of any table, declared for cleanup or not."""
    found = {}
    with closing(_read_only(db_path)) as db:
        for table in _tables(db):
            columns = [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')]
            where = " OR ".join(f'CAST("{column}" AS TEXT) LIKE ?' for column in columns)
            count = db.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where}', [f"%{tag}%"] * len(columns)).fetchone()[0]
            if count:
                found[table] = count
    return found


def schema(db_path: Path) -> dict[str, list[str]]:
    """Every table and its columns: what an integration scenario may name."""
    with closing(_read_only(db_path)) as db:
        return {table: [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')] for table in _tables(db)}


def count_where(db_path: Path, table: str, column: str, value: str) -> int:
    """Rows of a table whose column equals a value, through a read-only connection."""
    if not _IDENTIFIER.match(table) or not _IDENTIFIER.match(column):
        raise ValueError(f"invalid table or column name: {table!r}, {column!r}")
    with closing(_read_only(db_path)) as db:
        return db.execute(f'SELECT COUNT(*) FROM "{table}" WHERE CAST("{column}" AS TEXT) = ?', (value,)).fetchone()[0]
