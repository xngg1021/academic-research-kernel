"""Offline architecture checks; synthetic fixtures never import the target package."""
import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "docs/maintenance/ark-3.3.0/dependencies.py"


@pytest.fixture
def audit():
    assert SCRIPT.is_file(), "offline audit not implemented"
    spec = importlib.util.spec_from_file_location("ark_dependency_audit", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(tmp_path, **files):
    package = tmp_path / "academic_research_kernel"
    for name, text in {"__init__": "", "cli": "", **files}.items():
        path = package / (name + ".py")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return package


@pytest.mark.parametrize("statement", [
    "from . import cli as c",
    "from academic_research_kernel.cli import main",
    "import academic_research_kernel.cli as c",
    "import importlib as il; il.import_module('.cli', __package__)",
    "from importlib import import_module as load; n='cli'; load('.' + n, __package__)",
    "import importlib\ndef _mod(n): return importlib.import_module('.'+n, __package__)\n_mod('cli')",
])
def test_lower_cannot_import_entry(tmp_path, audit, statement):
    report = audit.scan(fixture(tmp_path, _stdlib=statement))
    assert ["_stdlib", "cli"] in report["upward"]


def test_loader_name_alone_does_not_identify_target(tmp_path, audit):
    p = fixture(tmp_path, _stdlib="import importlib\ndef _mod(n): return importlib.import_module('math')\n_mod('cli')")
    assert not audit.scan(p)['edges']


def test_cycle_and_nested_relative_import(tmp_path, audit):
    p = fixture(tmp_path, **{"research/__init__": "", "research/a": "from .. import b",
                             "b": "from .research import a"})
    r = audit.scan(p)
    assert r["cycles"] == [("b", "research.a")]
    assert not r["upward"]  # cycles matter even within one layer


def test_indirect_dispatch_is_not_import(tmp_path, audit):
    p = fixture(tmp_path, _stdlib="""
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from . import cli
label = 'academic_research_kernel.cli'
def _mod(name): return name
_mod('cli')
class ExampleMixin:
    def go(self, srv):
        srv._mod('cli')
        srv.run()
        self.from_host()
class Example(ExampleMixin): pass
""")
    r = audit.scan(p)
    assert not r['edges']
    assert r['delegated_edges'] == [('_stdlib', 'cli')]
    assert r['delegated_upward'] == [('_stdlib', 'cli')]
    assert {'mixin-base', 'mixin-dispatch', 'host', 'delegated'} <= {k for _, _, k, _ in r['sites']}


def test_alternative_dynamic_names(tmp_path, audit):
    p = fixture(tmp_path, _stdlib="""
import importlib as il
if flag:
    name = '.cli'
else:
    name = 'math'
il.import_module(name, __package__)
il.import_module(input(), __package__)
""")
    r = audit.scan(p)
    assert ["_stdlib", "cli"] in r['upward']
    assert {k for _, _, k, _ in r['sites']} >= {'external:lazy', 'unresolved'}


def test_worktree_guard(audit):
    r = audit.scan(audit.DEFAULT)
    assert len(r['files']) == len(list(audit.DEFAULT.rglob('*.py'))) >= 41
    assert not r['upward'], r['upward']
    assert not r['cycles'], r['cycles']
    assert not r['delegated_upward']
    assert not r['default_cycles']
    for edge in [('cli', 'research.analysis'), ('cli', 'mcp_server'), ('__init__', 'state_db'),
                 ('mcp_server', 'identity'), ('research.analysis', 'mcp_server')]:
        assert edge in r['edges']
