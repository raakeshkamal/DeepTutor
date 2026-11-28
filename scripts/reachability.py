#!/usr/bin/env python3
"""Reachable vs orphan Python files for the mastery-only build.

Seeds are the runtime entry points plus every class/config/route reference in
the six module manifests. Imports are resolved statically (AST), and string
literals that name a module (``importlib.import_module``, ``"module:Class"``
paths, tool names, entry-point strings) are resolved too, because a static
import graph alone misses dynamic loading.

Usage:
    python scripts/reachability.py                 # report buckets + totals
    python scripts/reachability.py --json         # machine-readable
    python scripts/reachability.py --bucket deeptutor/services
    python scripts/reachability.py --check        # exit 1 if a reachable file
                                                  # imports a missing module

The report is a *candidate* list. Before deleting a bucket, grep its files for
importlib / entry points / plugin strings / settings keys / tool names and run
the light gate (package import, app start, /health, one mastery turn).
"""

from __future__ import annotations

import argparse
import ast
from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ROOT / "deeptutor/modules/manifests"

# Strings that may name a module even when the reference is inside a string
# literal rather than an import statement.
MODULE_STRING = re.compile(r"\b((?:deeptutor|deeptutor_cli|deeptutor_web|scripts)(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\b")

# Infrastructure that is not reachable from the app roots but must survive.
PROTECTED_PREFIXES = (
    "scripts/litellm/tests/",           # proxy policy + HTTP contract tests
    "tests/fixtures/",                  # pytest fixtures
)
PROTECTED_NAMES = {
    "conftest.py",
    "tests/conftest.py",
    "tests/__init__.py",
    "deeptutor/learning/tests/__init__.py",
    "tests/runtime/test_mastery_tool_surface.py",
    "tests/api/test_mastery_compat.py",
    "tests/services/session/test_legacy_note_payload.py",
}


def tracked_python() -> list[str]:
    out = subprocess.check_output(["git", "ls-files", "*.py"], cwd=ROOT, text=True)
    return sorted(p for p in out.splitlines() if p)


def module_names(path: str) -> set[str]:
    """Every dotted name that could resolve to this file."""
    if path.endswith("/__init__.py"):
        base = path[: -len("/__init__.py")].replace("/", ".")
    elif path.endswith(".py"):
        base = path[:-3].replace("/", ".")
    else:
        return set()
    names = {base}
    # A package's __init__ also owns the package prefix.
    if path.endswith("/__init__.py"):
        names.add(base)
    return names


def build_index(files: list[str]) -> dict[str, str]:
    index: dict[str, str] = {}
    for path in files:
        for name in module_names(path):
            index.setdefault(name, path)
        # Also index by the source path without .py for relative-ish strings.
        index.setdefault(path[:-3].replace("/", "."), path)
    return index


def manifest_seeds() -> set[str]:
    seeds: set[str] = set()
    for path in sorted(MANIFESTS.glob("*.json")):
        row = json.loads(path.read_text())
        for kind in ("capabilities", "loops", "tools"):
            for spec in row.get(kind, {}).values():
                for key in ("class_path", "config_model"):
                    value = spec.get(key) if isinstance(spec, dict) else None
                    if isinstance(value, str):
                        seeds.add(value.split(":", 1)[0])
        for route in row.get("routes", []):
            ref = route.get("reference", "")
            if isinstance(ref, str) and ":" in ref:
                seeds.add(ref.split(":", 1)[0])
        for command in row.get("commands", []):
            if isinstance(command, dict) and isinstance(command.get("register"), str):
                seeds.add(command["register"].split(":", 1)[0])
        for service in row.get("services", []):
            if isinstance(service, str):
                seeds.add(service.split(":", 1)[0])
    return {s for s in seeds if s.startswith(("deeptutor", "deeptutor_cli"))}


def roots(index: dict[str, str]) -> set[str]:
    seed_files: set[str] = set()
    candidates = {
        "deeptutor/api/main.py",
        "deeptutor_cli/main.py",
        "deeptutor/app/facade.py",
        "deeptutor/runtime/bootstrap/builtin_capabilities.py",
        "deeptutor/modules/catalog.py",
        "deeptutor/tools/builtin_specs.py",
        "deeptutor/__init__.py",
        "deeptutor/__main__.py",
        "deeptutor_cli/__init__.py",
        "setup.py",
        "scripts/reachability.py",
        "scripts/litellm/serve.py",
        "scripts/litellm/proxy_hooks.py",
        "scripts/litellm/configure.py",
        "scripts/litellm/manage.py",
        "scripts/export_frontend_contracts.py",
    }
    for path in candidates:
        if (ROOT / path).is_file():
            seed_files.add(path)
    # MasteryPathCapability and everything beside it are a seed by contract.
    for path in (ROOT / "deeptutor/capabilities/mastery").rglob("*.py"):
        seed_files.add(path.relative_to(ROOT).as_posix())
    for module in manifest_seeds():
        # Exact module, plus any submodule of it.
        for name, path in index.items():
            if name == module or name.startswith(module + "."):
                seed_files.add(path)
    return seed_files


def referenced_modules(text: str, index: dict[str, str]) -> set[str]:
    found: set[str] = set()
    for name in MODULE_STRING.findall(text):
        # Longest-prefix match: "deeptutor.foo.bar:Baz" resolves to the file
        # owning the longest module prefix present in the index.
        parts = name.split(".")
        for cut in range(len(parts), 0, -1):
            candidate = ".".join(parts[:cut])
            if candidate in index:
                found.add(index[candidate])
                break
    return found


def analyse() -> dict:
    files = tracked_python()
    index = build_index(files)
    all_set = set(files)
    seed = roots(index)
    reachable = set(seed)
    # Also keep every __init__.py that owns a directory containing a seed.
    for path in list(seed):
        parts = Path(path).parts
        for i in range(1, len(parts)):
            init = "/".join(parts[:i]) + "/__init__.py"
            if init in all_set:
                reachable.add(init)

    # Fixpoint over static imports + string module references.
    queue = list(reachable)
    while queue:
        path = queue.pop()
        full = ROOT / path
        if not full.is_file():
            continue
        text = full.read_text(encoding="utf-8", errors="replace")
        deps: set[str] = set()
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        deps |= {p for n, p in index.items() if n == alias.name or n.startswith(alias.name + ".")}
                elif isinstance(node, ast.ImportFrom) and node.level:
                    # Relative import: resolve against the importing file's package.
                    owner = path.replace("/", ".")[:-3] if path.endswith(".py") else path
                    pkg_parts = owner.split(".")
                    if path.endswith("__init__.py"):
                        base = ".".join(pkg_parts[:-2])
                    else:
                        base = ".".join(pkg_parts[:-1])
                    parts = base.split(".")[: len(base.split(".")) - (node.level - 1)] if base else []
                    rel = ".".join([*parts, node.module or ""])
                    for cand in (rel, rel + ".__init__"):
                        deps |= {p for n, p in index.items() if n == cand or n.startswith(cand + ".")}
                    # "from . import sibling" has node.module is None; each
                    # imported name is a submodule of the package.
                    if not node.module:
                        for alias in node.names:
                            sibling = ".".join([*parts, alias.name])
                            deps |= {p for n, p in index.items()
                                     if n == sibling or n.startswith(sibling + ".")}
                elif isinstance(node, ast.ImportFrom) and node.module:
                    deps |= {p for n, p in index.items() if n == node.module or n.startswith(node.module + ".")}
        deps |= referenced_modules(text, index)
        for dep in deps:
            if dep not in reachable and dep in all_set:
                reachable.add(dep)
                queue.append(dep)
                parts = Path(dep).parts
                for i in range(1, len(parts)):
                    init = "/".join(parts[:i]) + "/__init__.py"
                    if init in all_set and init not in reachable:
                        reachable.add(init)
                        queue.append(init)

    def protected(path: str) -> bool:
        return (
            Path(path).name in {"__init__.py", "conftest.py"}
            or path in PROTECTED_NAMES
            or any(path.startswith(p) for p in PROTECTED_PREFIXES)
        )

    # Safety net: keep an orphan if any reachable/protected file mentions its
    # module name or path (dynamic loaders, settings keys, tool names).
    keep_text: list[str] = []
    for path in sorted(reachable | {p for p in files if protected(p)}):
        full = ROOT / path
        if full.is_file():
            keep_text.append(full.read_text(encoding="utf-8", errors="replace"))
    corpus = "\n".join(keep_text)
    for cfg in ("data/user/settings/main.yaml", "data/user/settings/agents.yaml", "pyproject.toml"):
        p = ROOT / cfg
        if p.is_file():
            corpus += "\n" + p.read_text(encoding="utf-8", errors="replace")

    orphans: set[str] = set()
    rescued: dict[str, str] = {}
    for path in files:
        if path in reachable or protected(path):
            continue
        names = module_names(path)
        stem = Path(path).stem
        if any(n in corpus for n in names) or f'"{stem}"' in corpus or f"'{stem}'" in corpus:
            rescued[path] = "named in reachable/config text"
            reachable.add(path)
            continue
        orphans.add(path)

    def lines(path: str) -> int:
        try:
            return sum(1 for _ in (ROOT / path).open(encoding="utf-8", errors="replace"))
        except OSError:
            return 0

    def bucket(path: str) -> str:
        parts = Path(path).parts
        return "/".join(parts[:2]) if len(parts) >= 2 else parts[0]

    buckets: dict[str, dict] = defaultdict(lambda: {"files": [], "lines": 0})
    for path in sorted(orphans):
        b = bucket(path)
        buckets[b]["files"].append(path)
        buckets[b]["lines"] += lines(path)

    return {
        "total_files": len(files),
        "total_lines": sum(lines(p) for p in files),
        "reachable_files": len(reachable),
        "reachable_lines": sum(lines(p) for p in reachable),
        "orphan_files": len(orphans),
        "orphan_lines": sum(lines(p) for p in orphans),
        "rescued": rescued,
        "buckets": {k: {"files": len(v["files"]), "lines": v["lines"], "paths": v["files"]}
                    for k, v in sorted(buckets.items(), key=lambda kv: -kv[1]["lines"])},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--bucket", help="print candidate paths for one bucket")
    ap.add_argument("--check", action="store_true", help="report unresolved imports in reachable files")
    args = ap.parse_args()
    result = analyse()
    if args.bucket:
        b = result["buckets"].get(args.bucket)
        if not b:
            print(f"no such bucket: {args.bucket}", file=sys.stderr)
            return 2
        print("\n".join(b["paths"]))
        return 0
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"tracked python: {result['total_files']} files / {result['total_lines']} lines")
    print(f"reachable:      {result['reachable_files']} files / {result['reachable_lines']} lines")
    print(f"orphan:         {result['orphan_files']} files / {result['orphan_lines']} lines")
    print(f"rescued by name in reachable/config text: {len(result['rescued'])}")
    print("\norphan buckets (files / lines):")
    for name, row in result["buckets"].items():
        print(f"  {name:32s} {row['files']:5d} / {row['lines']:7d}")
    if args.check:
        index = build_index(tracked_python())
        missing = []
        for path in sorted(ROOT.rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel not in set(index.values()):
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module]
                for mod in mods:
                    if mod.startswith(("deeptutor", "deeptutor_cli")) and not any(
                        n == mod or n.startswith(mod + ".") for n in index
                    ):
                        missing.append((rel, mod))
        for rel, mod in missing[:30]:
            print(f"  UNRESOLVED {rel}: {mod}")
        print(f"unresolved first-party imports: {len(missing)}")
        return 1 if missing else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
