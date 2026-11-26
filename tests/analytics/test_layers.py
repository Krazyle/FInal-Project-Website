"""
Guards for the analytics package's import rules (PLAN.md, "Analytics code layout").

1. Each file imports only from the layers below it:
     periods   -> nothing from the app
     common    -> periods
     topics    -> common, periods        (never each other)
     export    -> anything in the package
   and nothing imports through the package (`from app.analytics import ...`).
2. Every file can be imported on its own, in a fresh Python, so a circular
   import shows up here as a failing test rather than a site that won't start.
"""
import ast
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "app" / "analytics"
MODULES = sorted(p.stem for p in PACKAGE.glob("*.py") if p.stem != "__init__")

ALLOWED = {"periods": set(), "common": {"periods"}}
TOPIC_ALLOWED = {"common", "periods"}


def package_imports(name):
    """Sibling modules a file imports, plus whether it imports anything from the app at all."""
    tree = ast.parse((PACKAGE / f"{name}.py").read_text(encoding="utf-8"))
    siblings, from_app = set(), False
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 1 and node.module:                 # from .common import x
                siblings.add(node.module.split(".")[0])
            elif node.level == 1:                               # from . import x
                siblings.update(a.name for a in node.names)
            elif node.level > 1 or (node.module or "").startswith("app"):
                from_app = True
                if (node.module or "").startswith("app.analytics"):
                    siblings.add("<the package itself>")
        elif isinstance(node, ast.Import) and any(a.name.startswith("app") for a in node.names):
            from_app = True
    return siblings, from_app


@pytest.mark.parametrize("name", MODULES)
def test_imports_only_point_down(name):
    siblings, from_app = package_imports(name)
    if name == "export":
        assert "<the package itself>" not in siblings
        return
    allowed = ALLOWED.get(name, TOPIC_ALLOWED)
    assert siblings <= allowed, f"{name}.py imports {siblings - allowed}; allowed: {allowed or 'nothing'}"
    if name == "periods":
        assert not from_app, "periods.py must not import anything from the app"


@pytest.mark.parametrize("name", MODULES)
def test_each_file_imports_on_its_own(name):
    result = subprocess.run([sys.executable, "-c", f"import app.analytics.{name}"],
                            cwd=PACKAGE.parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
