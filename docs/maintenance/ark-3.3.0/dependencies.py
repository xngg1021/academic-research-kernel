"""Offline, explicit runtime-import site audit. Never loads the package being audited."""
import argparse
import ast
import json
from importlib.util import resolve_name
from itertools import product
from pathlib import Path


DEFAULT = Path(__file__).resolve().parents[3] / "src/academic_research_kernel"
# Roles, not ranks inferred from the current graph. New domain modules default to 6.
LAYERS = dict.fromkeys(("_version", "_stdlib"), 0) | {
    "interop": 3, "_state_execution_auth": 1, "_state_validators": 2, "_state_portable_io": 3,
    "_state_ceg_decisions": 4, "state_db": 5, "_mcp_catalog": 7,
    "_mcp_quant_handlers": 7, "_mcp_handlers": 8, "mcp_server": 9,
    "research.analysis": 10, "__init__": 10, "cli": 11, "__main__": 12,
}


def components(nodes, edges):
    # At this scale mutual reachability is simpler to inspect than low-link indices.
    adj = {n: set() for n in nodes}
    for a, b in edges:
        adj[a].add(b)
    reach = {}
    for n in adj:
        seen, stack = {n}, [n]
        while stack:
            new = adj[stack.pop()] - seen
            seen.update(new)
            stack.extend(new)
        reach[n] = seen
    return sorted({tuple(sorted(b for b in reach[a] if a in reach[b])) for a in adj})


class Sites(ast.NodeVisitor):
    def __init__(self, source, package, modules, events):
        self.source, self.package = source, package
        self.modules, self.events = modules, events
        self.alias = {"__import__": "__import__"}
        self.values = {"__name__": [source], "__package__": [package]}
        self.mixin = None

    def note(self, node, kind, target):
        self.events.add((self.modules[self.source], node.lineno, kind, target))

    def record(self, node, name, kind):
        root = self.package.split('.')[0]
        if name not in self.modules:
            kind = ('missing:' if name.startswith(root + '.') else 'external:') + kind
        self.note(node, kind, name)

    def strings(self, n) -> list:
        if isinstance(n, ast.Name):
            return self.values.get(n.id, [])
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return [n.value]
        if isinstance(n, ast.BoolOp) and isinstance(n.op, ast.Or):
            return self.strings(n.values[0])  # ARK: __package__ or literal
        if isinstance(n, ast.JoinedStr):
            parts = [self.strings(x.value) if isinstance(x, ast.FormattedValue) else self.strings(x)
                     for x in n.values]
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            parts = [self.strings(n.left), self.strings(n.right)]
        else:
            return []
        return [''.join(p) for p in product(*parts) if all(isinstance(x, str) for x in p)]

    def visit_Assign(self, node):
        self.generic_visit(node)
        for t in node.targets:
            self.bind(t, node.value)

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        self.bind(node.target, node.value)

    def bind(self, t, v):
        vals = self.strings(v)
        if isinstance(v, ast.Dict):
            try:
                vals = [ast.literal_eval(v)]
            except (ValueError, TypeError):
                vals = []
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "get":
            tables = self.strings(v.func.value)
            if len(tables) == 1 and isinstance(tables[0], dict):
                vals = list(tables[0].values())
        if isinstance(t, ast.Name):
            self.values[t.id] = vals
            self.alias[t.id] = self.qualified(v) if t.id not in {"srv", "active_srv"} else t.id
        if isinstance(t, (ast.Tuple, ast.List)):
            for i, name in enumerate(t.elts):
                if isinstance(name, ast.Name):
                    self.values[name.id] = [x[i] for x in vals if isinstance(x, tuple) and len(x) > i]

    def qualified(self, n):
        if isinstance(n, ast.Name):
            return self.alias.get(n.id, n.id)
        if isinstance(n, ast.Attribute):
            return self.qualified(n.value) + "." + n.attr
        return "?"

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef):
        if node.name == '_mod':
            # Recognize the package loader, not an unrelated function of the same name.
            old_values = self.values
            self.values = self.values.copy()
            marker = '<module argument>'
            if node.args.args:
                self.values[node.args.args[0].arg] = [marker]
            loader = any(isinstance(x, ast.Return) and isinstance(x.value, ast.Call)
                         and self.qualified(x.value.func) == 'importlib.import_module'
                         and len(x.value.args) == 2 and self.strings(x.value.args[0]) == ['.' + marker]
                         and self.strings(x.value.args[1]) == [self.package] for x in node.body)
            self.values = old_values
            self.alias[node.name] = 'ark._mod' if loader else '?'
        old = self.values, self.alias
        self.values, self.alias = self.values.copy(), self.alias.copy()
        for arg in ast.walk(node.args):
            if isinstance(arg, ast.arg):
                self.values.pop(arg.arg, None)
                self.alias[arg.arg] = arg.arg
        self.generic_visit(node)
        self.values, self.alias = old

    def visit_AsyncFunctionDef(self, node):
        self.visit_FunctionDef(node)

    def visit_If(self, node):
        if self.qualified(node.test) in {"typing.TYPE_CHECKING", "TYPE_CHECKING"}:
            for stmt in node.orelse:
                self.visit(stmt)
            return
        # Finite string guards such as CLI's importlib.{metadata,resources,util}.
        t = node.test
        if (isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.In)
                and isinstance(t.left, ast.Name) and isinstance(t.comparators[0], (ast.Tuple, ast.List))):
            vals = [self.strings(x) for x in t.comparators[0].elts]
            if all(len(v) == 1 for v in vals):
                old = self.values.copy()
                self.values[t.left.id] = [v[0] for v in vals]
                for stmt in node.body:
                    self.visit(stmt)
                self.values = old
                for stmt in node.orelse:
                    self.visit(stmt)
                return
        self.visit(t)
        before = self.values.copy(), self.alias.copy()
        for stmt in node.body:
            self.visit(stmt)
        left, left_alias = self.values, self.alias
        self.values, self.alias = before
        for stmt in node.orelse:
            self.visit(stmt)
        for key in left.keys() | self.values.keys():
            a, b = left.get(key, []), self.values.get(key, [])
            self.values[key] = a if a == b else a + [x for x in b if x not in a]
        for key in left_alias.keys() | self.alias.keys():
            if left_alias.get(key) != self.alias.get(key):
                self.alias[key] = '?'

    def visit_ClassDef(self, node):
        old = self.mixin
        self.mixin = {x.name for x in node.body if isinstance(x, ast.FunctionDef)} if node.name.endswith("Mixin") else None
        for base in node.bases:
            if ast.unparse(base).endswith("Mixin"):
                self.note(node, "mixin-base", ast.unparse(base))
        self.generic_visit(node)
        self.mixin = old

    def visit_Import(self, node):
        for a in node.names:
            self.record(node, a.name, "static")
            self.alias[a.asname or a.name.split('.')[0]] = a.name if a.asname else a.name.split('.')[0]

    def visit_ImportFrom(self, node):
        base = resolve_name('.' * node.level + (node.module or ''), self.package)
        for a in node.names:
            child = base + '.' + a.name
            self.record(node, child if child in self.modules else base, "static")
            self.alias[a.asname or a.name] = child

    def visit_Call(self, node):
        self.generic_visit(node)
        func = self.qualified(node.func)
        if func in {"srv._mod", "active_srv._mod"}:
            kind = "delegated"  # possible target via injected loader, not a direct import
        elif func in {"ark._mod", "importlib.import_module", "__import__",
                      self.package.split('.')[0] + '.cli._mod',
                      self.package.split('.')[0] + '.mcp_server._mod'}:
            kind = "lazy"
        else:
            if func.startswith(("srv.", "active_srv.")) or func == "sys.modules.get":
                self.note(node, "host", ast.unparse(node if func == "sys.modules.get" else node.func))
            elif self.mixin is not None and func.startswith("self.") and func[5:] not in self.mixin:
                self.note(node, "mixin-dispatch", ast.unparse(node.func))
            return
        kw = {k.arg: k.value for k in node.keywords}
        names = self.strings(node.args[0] if node.args else kw.get('name'))
        bases = self.strings(node.args[1] if len(node.args) > 1 else kw.get('package'))
        if func == '__import__' and (len(node.args) >= 5 or 'level' in kw):
            names = []  # explicit level/globals require a different resolution contract
        resolved = False
        for name in names:
            if not isinstance(name, str):
                continue
            if func.endswith('_mod'):
                name, bases = '.' + name, [self.package if func == 'ark._mod' else self.package.split('.')[0]]
            for base in bases if name.startswith('.') else [None]:
                try:
                    target = resolve_name(name, base)
                except (ImportError, ValueError):
                    continue
                self.record(node, target, kind)
                resolved = True
        if not resolved:
            self.note(node, "unresolved", ast.unparse(node))


def scan(package):
    modules, files, events = {}, {}, set()
    for f in sorted(package.rglob('*.py')):
        parts = f.relative_to(package).with_suffix('').parts
        key = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
        name = package.name + ('.' + key if key else '')
        modules[name], files[name] = key or '__init__', f
    if package.name not in modules:
        raise ValueError(f'package not found: {package}')
    for name, f in files.items():
        parent = name if f.name == '__init__.py' else name.rpartition('.')[0]
        Sites(name, parent, modules, events).visit(ast.parse(f.read_text(encoding='utf-8'), str(f)))
    edges = sorted({(s, modules[t]) for s, _, k, t in events if k in {'static', 'lazy'}})
    delegated = sorted({(s, modules[t]) for s, _, k, t in events if k == 'delegated'})
    def upward(pairs):
        return [(a, b) for a, b in pairs if LAYERS.get(a, 6) < LAYERS.get(b, 6)]

    def cycles(groups, pairs):
        return [g for g in groups if len(g) > 1 or (g[0], g[0]) in pairs]

    groups = components(modules.values(), edges)
    default_pairs = set(edges + delegated)
    default_groups = components(modules.values(), default_pairs)
    return dict(files={modules[n]: f.relative_to(package.parent).as_posix() for n, f in files.items()},
                sites=sorted(events), edges=edges, scc=groups,
                cycles=cycles(groups, edges), upward=[list(x) for x in upward(edges)],
                delegated_edges=delegated, delegated_upward=upward(delegated),
                default_cycles=cycles(default_groups, default_pairs))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--json', action='store_true', help='include all sites, paths and SCCs')
    r = scan(DEFAULT)
    if p.parse_args().json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"modules={len(r['files'])} edges={len(r['edges'])} SCCs={len(r['scc'])}")
        print('cycles:', r['cycles'], 'upward:', r['upward'])
        print('default host: delegated=', len(r['delegated_edges']), 'cycles=', r['default_cycles'],
              'delegated upward=', r['delegated_upward'])
    return int(bool(r['default_cycles'] or r['upward'] or r['delegated_upward']))


if __name__ == '__main__':
    raise SystemExit(main())
