"""Hybrid fault-localization MCP server (BM25 lexical search + AST call graph).

Exposes three tools to the orchestrator:

    search_codebase(query)                      -> ranked functions/methods/classes (BM25)
    get_call_graph(symbol_name)                 -> callers / callees from an AST call graph
    read_file_lines(filepath, start, end)       -> numbered source lines

plus a helper ``index_repository(repo_path)`` so the benchmark can switch repos
without restarting the server.

Run:
    python servers/localizer_server.py --repo /path/to/repo
    # or: TARGET_REPO_PATH=/path/to/repo python servers/localizer_server.py

NOTE: stdout is reserved for the MCP stdio protocol. All logging goes to stderr.
"""

import argparse
import ast
import asyncio
import builtins
import difflib
import logging
import os
import re
import sys
import threading
import time
import warnings
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import networkx as nx
from mcp.server.fastmcp import FastMCP
from rank_bm25 import BM25Okapi

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    stream=sys.stderr,
    format="%(asctime)s %(levelname)s [localizer] %(message)s",
)
log = logging.getLogger("localizer")

mcp = FastMCP("localizer")

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

SKIP_DIRS = frozenset(
    {
        "__pycache__", "node_modules", "venv", "env", "build", "dist",
        "site-packages", "htmlcov", "migrations_backup",
    }
)
MAX_FILE_BYTES = 1_000_000      # skip huge generated files
MAX_SOURCE_CHARS = 20_000       # cap text tokenized per function
MAX_READ_LINES = 400            # cap per read_file_lines call
MAX_AMBIGUOUS = 3               # link a call only if <= N candidate targets
MAX_PER_LEVEL = 25              # cap call-graph nodes returned per depth level
MAX_TOP_K = 30
SNIPPET_LINES = 6

# Container/str methods that would create noisy edges to unrelated user methods.
COMMON_METHODS = frozenset(
    {
        "append", "extend", "get", "items", "keys", "values", "join", "format",
        "split", "rsplit", "strip", "lstrip", "rstrip", "update", "add", "pop",
        "remove", "insert", "index", "count", "setdefault", "copy", "clear",
        "sort", "lower", "upper", "startswith", "endswith", "replace", "encode",
        "decode", "read", "write", "close", "open", "find", "discard",
        "readline", "readlines", "flush", "seek",
    }
)
BUILTIN_NAMES = frozenset(dir(builtins))

STOPWORDS = frozenset(
    {
        "self", "cls", "none", "true", "false", "return", "def", "class", "import",
        "from", "the", "an", "of", "to", "in", "is", "and", "or", "for", "with",
        "not", "if", "else", "elif", "this", "that", "it", "be", "as", "on", "by",
        "at", "when", "should", "does", "was", "are", "but", "we", "you", "can",
        "will", "have", "has", "use", "py", "pass", "try", "except", "raise",
    }
)

_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class CodeUnit:
    """A function, method or class found in the repository."""

    qualname: str
    name: str
    kind: str  # "function" | "method" | "class"
    module: str
    file: str  # repo-relative, posix style
    start_line: int
    end_line: int
    class_qual: str | None  # nearest enclosing class (used to resolve self.x())
    signature: str
    snippet: str
    is_test: bool
    tokens: list[str] = field(default_factory=list, repr=False)
    raw_calls: list[tuple[str, ...]] = field(default_factory=list, repr=False)


@dataclass(slots=True)
class ModuleInfo:
    """Per-module import table: local alias -> fully dotted target."""

    module: str
    file: str
    aliases: dict[str, str]


# --------------------------------------------------------------------------- #
# Tokenization
# --------------------------------------------------------------------------- #


def tokenize(text: str) -> list[str]:
    """Split text into lowercase tokens; identifiers keep full form + sub-words.

    ``get_user_name`` -> ``get_user_name, get, user, name``
    ``HTTPResponse``  -> ``httpresponse, http, response``
    """
    tokens: list[str] = []
    for word in _WORD_RE.findall(text):
        parts = [p.lower() for p in _CAMEL_RE.findall(word)]
        if len(parts) > 1:
            tokens.append(word.lower())
        tokens.extend(parts)
    return [t for t in tokens if len(t) > 1 and t not in STOPWORDS]


def _is_test_path(rel: str) -> bool:
    parts = rel.lower().split("/")
    name = parts[-1]
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


# --------------------------------------------------------------------------- #
# AST extraction
# --------------------------------------------------------------------------- #


class _CallCollector(ast.NodeVisitor):
    """Collect Call nodes of one function body, without entering nested defs."""

    def __init__(self) -> None:
        self.calls: list[ast.Call] = []

    def visit_Call(self, node: ast.Call) -> None:
        self.calls.append(node)
        self.generic_visit(node)

    def _skip(self, node: ast.AST) -> None:  # nested defs are their own units
        return None

    visit_FunctionDef = _skip
    visit_AsyncFunctionDef = _skip
    visit_ClassDef = _skip


def _flatten_callee(func: ast.expr) -> tuple[str, ...] | None:
    """Turn a call target into a name chain.

    ``foo()`` -> ("foo",); ``self.bar()`` -> ("self","bar");
    ``a.b.c()`` -> ("a","b","c"); ``x[0].m()`` -> ("?","m");
    ``super().m()`` -> ("super()","m").
    """
    parts: list[str] = []
    node: ast.expr = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "super"
    ):
        parts.append("super()")
    elif parts:
        parts.append("?")
    else:
        return None
    return tuple(reversed(parts))


def _signature(node: ast.AST) -> str:
    try:
        if isinstance(node, ast.ClassDef):
            bases = ", ".join(ast.unparse(b) for b in node.bases)
            return f"class {node.name}({bases})" if bases else f"class {node.name}"
        assert isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        return f"{prefix} {node.name}({ast.unparse(node.args)}){ret}"
    except Exception:  # pragma: no cover - exotic syntax
        return getattr(node, "name", "<unknown>")


def _module_name(rel: Path) -> str:
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) if parts else "__init__"


def _collect_imports(tree: ast.AST, module: str, is_pkg: bool) -> dict[str, str]:
    """Map local names to dotted import targets (relative imports resolved)."""
    aliases: dict[str, str] = {}
    mod_parts = [p for p in module.split(".") if p]
    pkg_parts = mod_parts if is_pkg else mod_parts[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    aliases[a.asname] = a.name
                else:
                    top = a.name.split(".")[0]
                    aliases[top] = top
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                keep = len(pkg_parts) - (node.level - 1)
                if keep < 0:
                    continue
                base = pkg_parts[:keep]
            else:
                base = []
            if node.module:
                base = base + node.module.split(".")
            base_s = ".".join(base)
            for a in node.names:
                if a.name == "*":
                    continue
                aliases[a.asname or a.name] = f"{base_s}.{a.name}" if base_s else a.name
    return aliases


def _extract_units(
    tree: ast.AST, module: str, rel: str, lines: list[str]
) -> list[CodeUnit]:
    """Extract every function / method / class (including nested ones)."""
    units: list[CodeUnit] = []
    seen: set[str] = set()
    path_tokens = tokenize(rel)
    is_test = _is_test_path(rel)

    def add(
        node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
        kind: str,
        scope: list[str],
        owner: str | None,
    ) -> CodeUnit:
        qual = f"{module}.{'.'.join([*scope, node.name])}"
        start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        end = getattr(node, "end_lineno", None) or node.lineno
        if qual in seen:  # property setters, conditional redefinitions
            qual = f"{qual}@L{start}"
        seen.add(qual)

        sig = _signature(node)
        doc = ast.get_docstring(node) or ""
        if isinstance(node, ast.ClassDef):
            members = " ".join(
                n.name
                for n in node.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            )
            text = f"{sig}\n{doc}\n{members}"
        else:
            text = "\n".join(lines[start - 1 : end])[:MAX_SOURCE_CHARS]

        unit = CodeUnit(
            qualname=qual,
            name=node.name,
            kind=kind,
            module=module,
            file=rel,
            start_line=start,
            end_line=end,
            class_qual=owner,
            signature=sig,
            snippet="\n".join(lines[start - 1 : min(end, start - 1 + SNIPPET_LINES)]),
            is_test=is_test,
            tokens=tokenize(node.name) * 3 + path_tokens + tokenize(text),
        )
        if not isinstance(node, ast.ClassDef):
            collector = _CallCollector()
            for stmt in node.body:
                collector.visit(stmt)
            chains = {_flatten_callee(c.func) for c in collector.calls}
            unit.raw_calls = sorted(c for c in chains if c)
        units.append(unit)
        return unit

    stmt_like: tuple[type, ...] = (ast.stmt, ast.ExceptHandler)
    if hasattr(ast, "match_case"):
        stmt_like += (ast.match_case,)

    def walk(
        nodes: list[ast.AST], scope: list[str], owner: str | None, in_class: bool
    ) -> None:
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                unit = add(node, "method" if in_class else "function", scope, owner)
                walk(node.body, [*scope, node.name], owner, False)
                del unit
            elif isinstance(node, ast.ClassDef):
                unit = add(node, "class", scope, owner)
                walk(node.body, [*scope, node.name], unit.qualname, True)
            else:  # defs hidden inside if / try / with / for ...
                children = [c for c in ast.iter_child_nodes(node) if isinstance(c, stmt_like)]
                if children:
                    walk(children, scope, owner, in_class)

    walk(list(ast.iter_child_nodes(tree)), [], None, False)
    return units


# --------------------------------------------------------------------------- #
# Call resolution (heuristic, static)
# --------------------------------------------------------------------------- #


class _CallResolver:
    """Resolve raw call chains to project-internal CodeUnit qualnames."""

    def __init__(
        self,
        units: dict[str, CodeUnit],
        modules: dict[str, ModuleInfo],
        module_index: dict[str, str],
    ) -> None:
        self.units = units
        self.modules = modules
        self.module_index = module_index
        self.internal_roots = {k.split(".")[0] for k in module_index}
        self.methods: dict[str, list[str]] = defaultdict(list)
        self.top_level: dict[str, list[str]] = defaultdict(list)
        for q, u in units.items():
            if u.kind == "method":
                self.methods[u.name].append(q)
            else:
                self.top_level[u.name].append(q)

    # -- public ----------------------------------------------------------- #

    def resolve(self, unit: CodeUnit, chain: tuple[str, ...]) -> list[str]:
        found = (
            self._resolve_name(unit, chain[0])
            if len(chain) == 1
            else self._resolve_attr(unit, chain)
        )
        out: list[str] = []
        for q in found:
            q = self._ctor(q)
            if q != unit.qualname and q not in out:
                out.append(q)
        return out

    # -- helpers ---------------------------------------------------------- #

    def _ctor(self, qual: str) -> str:
        """Calling a class really runs its __init__."""
        if self.units[qual].kind == "class":
            init = f"{qual}.__init__"
            if init in self.units:
                return init
        return qual

    def _resolve_dotted(self, target: str) -> str | None:
        if target in self.units:
            return target
        parts = target.split(".")
        for i in range(len(parts) - 1, 0, -1):
            mod = self.module_index.get(".".join(parts[:i]))
            if mod:
                cand = f"{mod}.{'.'.join(parts[i:])}"
                if cand in self.units:
                    return cand
        return None

    def _by_method(self, attr: str, exclude_class: str | None = None) -> list[str]:
        if attr in COMMON_METHODS:
            return []
        cands = [
            q
            for q in self.methods.get(attr, [])
            if exclude_class is None or self.units[q].class_qual != exclude_class
        ]
        return cands if 0 < len(cands) <= MAX_AMBIGUOUS else []

    def _resolve_name(self, unit: CodeUnit, name: str) -> list[str]:
        mod = self.modules[unit.module]

        # 1. lexical scopes: nested functions, then module level
        prefix = unit.qualname
        while "." in prefix:
            prefix = prefix.rsplit(".", 1)[0]
            parent = self.units.get(prefix)
            if parent is not None and parent.kind == "class":
                continue  # class scope is not visible from method bodies
            cand = f"{prefix}.{name}"
            if cand in self.units:
                return [cand]
            if prefix == unit.module:
                break

        # 2. imports
        target = mod.aliases.get(name)
        if target:
            resolved = self._resolve_dotted(target)
            if resolved:
                return [resolved]
            if target.split(".")[0] not in self.internal_roots:
                return []  # external library
            name = target.rsplit(".", 1)[-1]  # re-export: fall back to name lookup

        # 3. unique-ish global fallback
        if name in BUILTIN_NAMES:
            return []
        cands = self.top_level.get(name, [])
        return cands if 0 < len(cands) <= MAX_AMBIGUOUS else []

    def _resolve_attr(self, unit: CodeUnit, chain: tuple[str, ...]) -> list[str]:
        head, attr = chain[0], chain[-1]

        if head in ("self", "cls") and len(chain) == 2:
            if unit.class_qual:
                cand = f"{unit.class_qual}.{attr}"
                if cand in self.units:
                    return [cand]
            return self._by_method(attr)  # inherited method

        if head == "super()" and len(chain) == 2:
            return self._by_method(attr, exclude_class=unit.class_qual)

        mod = self.modules[unit.module]
        if head in mod.aliases:
            target = mod.aliases[head]
            resolved = self._resolve_dotted(".".join([target, *chain[1:]]))
            if resolved:
                return [resolved]
            if target.split(".")[0] not in self.internal_roots:
                return []  # np.array(), os.path.join(), ...
        elif f"{unit.module}.{head}" in self.units:  # Foo.create() in same module
            cand = f"{unit.module}.{'.'.join(chain)}"
            if cand in self.units:
                return [cand]

        return self._by_method(attr)


# --------------------------------------------------------------------------- #
# Repository index
# --------------------------------------------------------------------------- #


def _brief(u: CodeUnit) -> dict[str, Any]:
    return {
        "symbol": u.qualname,
        "kind": u.kind,
        "file": u.file,
        "start_line": u.start_line,
        "end_line": u.end_line,
    }


@dataclass
class RepoIndex:
    """BM25 index + call graph over one repository."""

    root: Path
    units: dict[str, CodeUnit]
    graph: nx.DiGraph
    bm25: BM25Okapi | None
    doc_ids: list[str]
    by_name: dict[str, list[str]]
    n_files: int
    n_parse_errors: int
    build_seconds: float

    def stats(self) -> dict[str, Any]:
        kinds: dict[str, int] = defaultdict(int)
        for u in self.units.values():
            kinds[u.kind] += 1
        return {
            "repo": str(self.root),
            "files_indexed": self.n_files,
            "files_failed_to_parse": self.n_parse_errors,
            "functions": kinds["function"],
            "methods": kinds["method"],
            "classes": kinds["class"],
            "call_edges": self.graph.number_of_edges(),
            "index_seconds": round(self.build_seconds, 2),
        }

    # -- search ----------------------------------------------------------- #

    def search(self, query: str, top_k: int, include_tests: bool) -> list[dict[str, Any]]:
        q_tokens = list(dict.fromkeys(tokenize(query)))
        if not q_tokens or self.bm25 is None:
            return []
        scores = self.bm25.get_scores(q_tokens)
        results: list[dict[str, Any]] = []
        for i in scores.argsort()[::-1]:
            score = float(scores[i])
            if score <= 0:
                break
            unit = self.units[self.doc_ids[i]]
            if unit.is_test and not include_tests:
                continue
            item = _brief(unit)
            item.update(
                score=round(score, 3),
                signature=unit.signature,
                snippet=unit.snippet,
                num_callers=self.graph.in_degree(unit.qualname),
                num_callees=self.graph.out_degree(unit.qualname),
            )
            results.append(item)
            if len(results) >= top_k:
                break
        return results

    # -- call graph ------------------------------------------------------- #

    def resolve_symbol(self, symbol: str) -> list[str]:
        sym = symbol.strip().removesuffix("()")
        if sym in self.units:
            return [sym]
        simple = sym.rsplit(".", 1)[-1]
        matches = []
        for q in self.by_name.get(simple, []):
            base = q.split("@L")[0]
            if "." not in sym or base == sym or base.endswith("." + sym):
                matches.append(q)
        matches.sort(key=lambda q: (self.units[q].is_test, q))
        return matches[:5]

    def suggest(self, symbol: str) -> list[str]:
        simple = symbol.strip().removesuffix("()").rsplit(".", 1)[-1]
        names = difflib.get_close_matches(simple, list(self.by_name), n=5, cutoff=0.7)
        return [self.units[self.by_name[n][0]].qualname for n in names]

    def _bfs(self, start: str, depth: int, forward: bool) -> list[dict[str, Any]]:
        seen = {start}
        frontier = [start]
        levels: list[dict[str, Any]] = []
        for d in range(1, depth + 1):
            nxt: list[str] = []
            for node in frontier:
                neighbours = self.graph.successors(node) if forward else self.graph.predecessors(node)
                for m in sorted(neighbours):
                    if m not in seen:
                        seen.add(m)
                        nxt.append(m)
            if not nxt:
                break
            shown = nxt[:MAX_PER_LEVEL]
            levels.append(
                {
                    "depth": d,
                    "truncated": len(nxt) > MAX_PER_LEVEL,
                    "symbols": [_brief(self.units[m]) for m in shown],
                }
            )
            frontier = shown
        return levels

    def neighbourhood(self, qualname: str, depth: int) -> dict[str, Any]:
        unit = self.units[qualname]
        info = _brief(unit)
        info["signature"] = unit.signature
        info["callers"] = self._bfs(qualname, depth, forward=False)
        info["callees"] = self._bfs(qualname, depth, forward=True)
        return info


def _iter_py_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in SKIP_DIRS and not d.startswith(".") and not d.endswith(".egg-info")
        )
        for fname in sorted(filenames):
            if not fname.endswith(".py"):
                continue
            path = Path(dirpath) / fname
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            yield path


def build_index(root: Path) -> RepoIndex:
    """Parse every .py file, build the BM25 corpus and the call graph."""
    t0 = time.perf_counter()
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Not a directory: {root}")

    units: dict[str, CodeUnit] = {}
    modules: dict[str, ModuleInfo] = {}
    module_index: dict[str, str] = {}
    n_files = n_errors = 0

    for path in _iter_py_files(root):
        rel = path.relative_to(root)
        rel_posix = rel.as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text, filename=rel_posix)
        except (SyntaxError, ValueError, RecursionError, OSError) as exc:
            n_errors += 1
            log.debug("skip %s: %s", rel_posix, exc)
            continue

        module = _module_name(rel)
        modules[module] = ModuleInfo(
            module, rel_posix, _collect_imports(tree, module, rel.name == "__init__.py")
        )
        module_index[module] = module
        parts = module.split(".")
        if len(parts) > 1 and parts[0] in ("src", "lib"):  # src-layout packages
            module_index.setdefault(".".join(parts[1:]), module)

        for unit in _extract_units(tree, module, rel_posix, text.splitlines()):
            units[unit.qualname] = unit
        n_files += 1

    # BM25 over all units
    doc_ids = list(units)
    corpus = [units[q].tokens for q in doc_ids]
    bm25 = BM25Okapi(corpus) if any(corpus) else None

    # Call graph
    graph = nx.DiGraph()
    graph.add_nodes_from(units)
    resolver = _CallResolver(units, modules, module_index)
    for qual, unit in units.items():
        for chain in unit.raw_calls:
            for callee in resolver.resolve(unit, chain):
                graph.add_edge(qual, callee)

    by_name: dict[str, list[str]] = defaultdict(list)
    for qual, unit in units.items():
        by_name[unit.name].append(qual)
        unit.tokens = []  # free memory; BM25 keeps what it needs
        unit.raw_calls = []

    index = RepoIndex(
        root=root,
        units=units,
        graph=graph,
        bm25=bm25,
        doc_ids=doc_ids,
        by_name=dict(by_name),
        n_files=n_files,
        n_parse_errors=n_errors,
        build_seconds=time.perf_counter() - t0,
    )
    log.info("indexed %s", index.stats())
    return index


# --------------------------------------------------------------------------- #
# Server state
# --------------------------------------------------------------------------- #

_lock = threading.Lock()
_index: RepoIndex | None = None


def _get_index() -> RepoIndex:
    """Return the active index, lazily building it from TARGET_REPO_PATH."""
    global _index
    with _lock:
        if _index is None:
            repo = os.environ.get("TARGET_REPO_PATH")
            if not repo:
                raise RuntimeError(
                    "No repository indexed. Call index_repository(repo_path) "
                    "or set TARGET_REPO_PATH."
                )
            _index = build_index(Path(repo))
        return _index


def _safe_path(root: Path, filepath: str) -> Path | None:
    """Resolve filepath inside root; return None on traversal or .git access."""
    candidate = (root / filepath).resolve()
    try:
        rel = candidate.relative_to(root)
    except ValueError:
        return None
    if ".git" in rel.parts:
        return None
    return candidate


# --------------------------------------------------------------------------- #
# MCP tools
# --------------------------------------------------------------------------- #


@mcp.tool()
async def index_repository(repo_path: str) -> dict[str, Any]:
    """Index (or re-index) a Python repository. Replaces any previous index.

    Call this once per repository before searching. Returns index statistics.
    """
    global _index
    try:
        index = await asyncio.to_thread(build_index, Path(repo_path))
    except ValueError as exc:
        return {"error": str(exc)}
    with _lock:
        _index = index
    return index.stats()


@mcp.tool()
def search_codebase(
    query: str, top_k: int = 10, include_tests: bool = False
) -> dict[str, Any]:
    """BM25 keyword search over functions, methods and classes.

    Paste keywords from the issue: error messages, function/class names,
    parameter names. Identifiers are split (snake_case / CamelCase) so
    ``get_user_name`` also matches "user" and "name". Results are ranked best
    first and include file, line range, signature, a short snippet and how many
    callers/callees each symbol has (use get_call_graph to explore them).

    Args:
        query: Free-text or keywords (an issue title works well).
        top_k: Number of results (1-30).
        include_tests: Also return symbols defined in test files (default False).
    """
    index = _get_index()
    top_k = max(1, min(top_k, MAX_TOP_K))
    results = index.search(query, top_k, include_tests)
    return {"query": query, "num_results": len(results), "results": results}


@mcp.tool()
def get_call_graph(symbol_name: str, depth: int = 1) -> dict[str, Any]:
    """Show who calls a symbol and what it calls (AST-based call graph).

    Use after search_codebase to move from a suspicious function to the code
    that feeds it (callers) or the helpers it relies on (callees).

    Args:
        symbol_name: Qualified (``pkg.mod.Class.method``) or partial
            (``Class.method`` / ``method``) name. Ambiguous names return up to
            5 matches.
        depth: How many hops to follow in each direction (1-3).
    """
    index = _get_index()
    depth = max(1, min(depth, 3))
    matches = index.resolve_symbol(symbol_name)
    if not matches:
        return {
            "error": f"Symbol '{symbol_name}' not found.",
            "suggestions": index.suggest(symbol_name),
        }
    return {
        "query": symbol_name,
        "num_matches": len(matches),
        "matches": [index.neighbourhood(q, depth) for q in matches],
        "note": "Edges are resolved statically; dynamic dispatch may be missing.",
    }


@mcp.tool()
def describe_symbols(
    names: list[str],
    skip_symbols: list[str] | None = None,
    skip_ranges: list[str] | None = None,
    max_lines: int = 40,
    max_symbols: int = 10,
) -> dict[str, Any]:
    """Return the source of repository functions/classes by (partial) name.

    Used to show the patch writer the code that the located code *uses* or that a
    failing test mentions. Test code is excluded and unknown or ambiguous names
    (more than 3 non-test matches, e.g. ``get``) are ignored. For methods the
    signatures of the other methods of the same class are included.

    Args:
        names: Identifiers to look up.
        skip_symbols: Qualified names that were already shown.
        skip_ranges: ``"file:start-end"`` ranges that were already shown.
        max_lines: Max source lines per symbol.
        max_symbols: Max symbols returned.
    """
    index = _get_index()
    skip = set(skip_symbols or [])
    ranges: list[tuple[str, int, int]] = []
    for r in skip_ranges or []:
        try:
            f, rng = r.rsplit(":", 1)
            a, b = rng.split("-")
            ranges.append((f, int(a), int(b)))
        except ValueError:
            continue

    symbols: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name in names[:60]:
        matches = [q for q in index.resolve_symbol(name) if not index.units[q].is_test]
        if not matches or len(matches) > 3:
            continue
        for q in matches:
            unit = index.units[q]
            if q in seen or q in skip or len(symbols) >= max_symbols:
                continue
            if any(f == unit.file and a <= unit.start_line and unit.end_line <= b for f, a, b in ranges):
                continue
            path = _safe_path(index.root, unit.file)
            if path is None or not path.is_file():
                continue
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            end = min(unit.end_line, unit.start_line + max(1, max_lines) - 1, len(lines))
            entry: dict[str, Any] = {
                "symbol": unit.qualname,
                "kind": unit.kind,
                "file": unit.file,
                "start_line": unit.start_line,
                "end_line": unit.end_line,
                "truncated": end < unit.end_line,
                "source": "\n".join(f"{n:>6} | {lines[n - 1]}" for n in range(unit.start_line, end + 1)),
            }
            if unit.class_qual:
                entry["class_api"] = [
                    u.signature for u in index.units.values()
                    if u.class_qual == unit.class_qual and u.qualname != unit.qualname and not u.is_test
                ][:15]
            seen.add(q)
            symbols.append(entry)
    return {"num_symbols": len(symbols), "symbols": symbols}


@mcp.tool()
def read_file_lines(filepath: str, start_line: int, end_line: int) -> dict[str, Any]:
    """Read a range of lines (1-indexed, inclusive) from a file in the repo.

    Output lines are prefixed with their line number so patches can reference
    them exactly. At most 400 lines are returned per call.

    Args:
        filepath: Path relative to the repository root.
        start_line: First line to read (>= 1).
        end_line: Last line to read (inclusive).
    """
    index = _get_index()
    path = _safe_path(index.root, filepath)
    if path is None:
        return {"error": f"Path '{filepath}' is outside the repository."}
    if not path.is_file():
        return {"error": f"File not found: {filepath}"}

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lines)
    start = max(1, start_line)
    end = max(start, end_line)
    if start > total:
        return {"error": f"start_line {start} is past end of file ({total} lines)."}

    truncated = end - start + 1 > MAX_READ_LINES
    end = min(end, total, start + MAX_READ_LINES - 1)
    content = "\n".join(f"{n:>6} | {lines[n - 1]}" for n in range(start, end + 1))
    return {
        "filepath": path.relative_to(index.root).as_posix(),
        "start_line": start,
        "end_line": end,
        "total_lines": total,
        "truncated": truncated,
        "content": content,
    }


# --------------------------------------------------------------------------- #
# Entrypoint
# --------------------------------------------------------------------------- #


def main() -> None:
    parser = argparse.ArgumentParser(description="Localizer MCP server")
    parser.add_argument("--repo", help="Repository to index (sets TARGET_REPO_PATH).")
    parser.add_argument("--transport", choices=["stdio", "sse"], default="stdio")
    args = parser.parse_args()
    if args.repo:
        os.environ["TARGET_REPO_PATH"] = args.repo
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
