"""
CLAUDE.md rule 1, checked automatically: pages contain no SQL.

A "page file" is any module in app/ that creates a Flask Blueprint (auth,
customer, desk, manager, admin, and any added later). Each one is read as
Python source (the ast module, the same approach as tests/analytics/test_layers.py)
and must not:
  * call .execute(), .executemany(), .executescript() or .commit()
  * import sqlite3
  * contain SQL text such as "SELECT ... FROM" or "UPDATE users SET"
Database work belongs in a service module; the page calls it.
"""
import ast
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"
DB_CALLS = {"execute", "executemany", "executescript", "commit"}
SQL_TEXT = re.compile(r"\bSELECT\b.+\bFROM\b|\bINSERT\s+INTO\b|\bUPDATE\s+\w+\s+SET\b|\bDELETE\s+FROM\b",
                      re.DOTALL)


def page_files():
    return sorted(p for p in APP.glob("*.py") if "Blueprint(" in p.read_text(encoding="utf-8"))


def database_code_in(source):
    """Every piece of database code in some Python source, as readable strings."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in DB_CALLS:
            found.append(f"line {node.lineno}: .{node.func.attr}()")
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
            if "sqlite3" in names:
                found.append(f"line {node.lineno}: import sqlite3")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and SQL_TEXT.search(node.value):
            found.append(f"line {node.lineno}: SQL text {node.value.strip()[:40]!r}")
    return found


def test_the_page_files_are_found():
    assert {p.stem for p in page_files()} >= {"auth", "customer", "desk", "manager", "admin"}


@pytest.mark.parametrize("page", page_files(), ids=lambda p: p.name)
def test_page_has_no_database_code(page):
    assert database_code_in(page.read_text(encoding="utf-8")) == []


def test_the_check_really_finds_database_code():
    """So this test can't pass by finding nothing: a made-up page full of SQL."""
    bad_page = '''
import sqlite3
def view(db):
    db.execute("SELECT name FROM locations WHERE id = ?", (1,))
    db.execute("""UPDATE users
                  SET full_name = ? WHERE id = ?""", ("x", 1))
    db.commit()
'''
    assert len(database_code_in(bad_page)) == 6     # import, 2 calls + their 2 SQL texts, commit
    assert database_code_in('"""Pages are thin. No SQL here."""') == []
