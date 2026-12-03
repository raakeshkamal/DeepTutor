#!/usr/bin/env python3
"""Reachable / possibly-orphan / definitely-orphan Python files.

Roots are the runtime entry points, every string declared in the six module
manifests, every ``__main__`` module, and script-only files that are executed
rather than imported (notably ``scripts/litellm/``). Imports are resolved
statically (AST, including relative and from-dot forms) and string literals
naming a module are resolved too, because an import-only model misses dynamic
loading.

Usage:
    python scripts/reachability.py                 # corrected report
    python scripts/reachability.py --labels       # per-file classification
    python scripts/reachability.py --json         # machine-readable
    python scripts/reachability.py --bucket deeptutor/services
    python scripts/reachability.py --check        # unresolved first-party imports

Only ``definitely-orphan`` files are deletion candidates. Before deleting a
bucket, run scripts/check_references.py and the light gate.
"""
from __future__ import annotations
import argparse, ast, json
from collections import defaultdict
from pathlib import Path
import re, subprocess, sys

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ROOT / "deeptutor/modules/manifests"
MODULE_STRING = re.compile(r"\b((?:deeptutor|deeptutor_cli|deeptutor_web|scripts)(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\b")
MODULE_ATTR = re.compile(r"^([A-Za-z_][\w.]*):([A-Za-z_]\w*)$")

# Executed as scripts, never imported. scripts/litellm is the pinned proxy
# entry point and is a false positive in an import-only model.
SCRIPT_ROOT_PREFIXES = (
    "scripts/litellm/", "scripts/build_router_index.py", "scripts/export_frontend_contracts.py",
    "scripts/check_references.py", "scripts/reachability.py", "scripts/web_reachability.py",
    "scripts/install_extras.py", "scripts/start_web.py", "scripts/start_tour.py",
)
PROTECTED_PREFIXES = (
    "tests/", "deeptutor/learning/tests/", "scripts/litellm/tests/", "tests/fixtures/",
)
PROTECTED_NAMES = {
    "conftest.py", "tests/conftest.py", "tests/__init__.py",
    "deeptutor/learning/tests/__init__.py",
    "tests/runtime/test_mastery_tool_surface.py", "tests/api/test_mastery_compat.py",
    "tests/api/test_mastery_path_reviews.py", "tests/api/test_mastery_path_turn_cancellation.py",
    "tests/services/session/test_legacy_note_payload.py",
    "tests/modules/test_manifest_references.py",
    "scripts/litellm/tests/test_http_proxy.py", "scripts/litellm/tests/test_policy.py",
}
APP_ROOTS = {
    "deeptutor/api/main.py", "deeptutor_cli/main.py", "deeptutor/app/facade.py",
    "deeptutor/runtime/bootstrap/builtin_capabilities.py", "deeptutor/modules/catalog.py",
    "deeptutor/tools/builtin_specs.py", "deeptutor/__init__.py", "deeptutor/__main__.py",
    "deeptutor_cli/__init__.py", "deeptutor_cli/__main__.py", "setup.py",
    "scripts/check_references.py", "scripts/reachability.py", "scripts/web_reachability.py",
}


def tracked_python():
    """Working-copy Python files, as ``jj`` sees them.

    ``jj`` owns this checkout. ``git ls-files`` reports the git index, which
    still lists files jj already deleted, and reading them then crashes here.
    """
    try:
        out = subprocess.check_output(
            ["jj", "file", "list"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        )
        return sorted(p for p in out.splitlines() if p.endswith(".py"))
    except (OSError, subprocess.CalledProcessError):
        out = subprocess.check_output(["git", "ls-files", "*.py"], cwd=ROOT, text=True)
        return sorted(p for p in out.splitlines() if p)


def module_names(path):
    if path.endswith("/__init__.py"):
        base = path[: -len("/__init__.py")].replace("/", ".")
    elif path.endswith(".py"):
        base = path[:-3].replace("/", ".")
    else:
        return set()
    return {base}


def build_index(files):
    """Map a dotted module name to exactly one file: its .py or its __init__.py.

    Earlier versions let `import deeptutor.services` resolve to every file under
    that directory, which made whole packages look reachable. Longest-prefix
    resolution in resolve() handles submodules explicitly instead.
    """
    index = {}
    for path in files:
        for name in module_names(path):
            index.setdefault(name, path)
    return index


def resolve(name, index):
    """One module name -> one file (longest existing prefix)."""
    parts = name.split(".")
    for cut in range(len(parts), 0, -1):
        cand = ".".join(parts[:cut])
        if cand in index:
            return {index[cand]}
    return set()


def manifest_roots(files, index):
    """Every string-declared path in every manifest becomes a root."""
    roots = set()
    for mpath in sorted(MANIFESTS.glob("*.json")):
        d = json.loads(mpath.read_text())
        # A manifest "paths" entry that names an exact FILE is a string-declared
        # reference and therefore a root. Directory prefixes are packaging
        # ownership metadata (check_references.py asserts they exist).
        for prefix in d.get("paths", []):
            if (ROOT / prefix).is_file() and prefix in files:
                roots.add(prefix)
        refs = []
        for kind in ("capabilities", "loops", "tools"):
            for spec in d.get(kind, {}).values():
                for key in ("class_path", "config_model"):
                    if isinstance(spec, dict) and isinstance(spec.get(key), str):
                        refs.append(spec[key])
        for route in d.get("routes", []):
            refs.append(route.get("reference", ""))
        for command in d.get("commands", []):
            refs.append(command.get("register", ""))
        for service in d.get("services", []):
            refs.extend([service.get("start", ""), service.get("stop", "")])
        for ref in refs:
            m = MODULE_ATTR.match(ref)
            if not m:
                continue
            mod = m.group(1)
            roots |= resolve(mod, index)
    return roots


def script_roots(files):
    roots = set()
    for f in files:
        if f.endswith("/__main__.py"):
            roots.add(f)
        if any(f == p or f.startswith(p) for p in SCRIPT_ROOT_PREFIXES):
            roots.add(f)
        elif f.startswith("scripts/") and f.endswith(".py"):
            text = (ROOT / f).read_text(encoding="utf-8", errors="replace")
            if text.startswith("#!") or '__name__ == "__main__"' in text:
                roots.add(f)
    return roots


def referenced_modules(tree, index):
    """Resolve only *string literals* that name a module (import_module,
    class-path strings). Raw-text regexes also match comments/docstrings and
    wrongly keep whole packages alive."""
    found = set()
    if tree is None: return found
    strings = [n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    for value in strings:
        for name in MODULE_STRING.findall(value):
            parts = name.split(".")
            for cut in range(len(parts), 0, -1):
                cand = ".".join(parts[:cut])
                if cand in index:
                    found.add(index[cand]); break
    return found


def analyse():
    files = tracked_python(); all_set = set(files); index = build_index(files)
    extra_roots = set()
    for f in (ROOT / "deeptutor/capabilities/mastery").rglob("*.py"):
        extra_roots.add(f.relative_to(ROOT).as_posix())
    seeds = ({p for p in APP_ROOTS if (ROOT / p).is_file()}
             | extra_roots | manifest_roots(files, index) | script_roots(files))
    reachable = set(seeds)
    for path in list(seeds):
        parts = Path(path).parts
        for i in range(1, len(parts)):
            init = "/".join(parts[:i]) + "/__init__.py"
            if init in all_set: reachable.add(init)

    queue = list(reachable)
    while queue:
        path = queue.pop()
        full = ROOT / path
        if not full.is_file(): continue
        text = full.read_text(encoding="utf-8", errors="replace")
        deps = set()
        try: tree = ast.parse(text)
        except SyntaxError: tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        deps |= resolve(alias.name, index)
                elif isinstance(node, ast.ImportFrom) and node.level:
                    owner = path[:-3].replace("/", ".") if path.endswith(".py") else path
                    pkg = owner.split(".")[:-1]
                    base = ".".join(pkg[:len(pkg) - (node.level - 1)]) if node.level > 1 else ".".join(pkg)
                    rel = ".".join([x for x in (base, node.module) if x]) if node.module else base
                    deps |= resolve(rel, index)
                    if not node.module:
                        for alias in node.names:
                            sib = ".".join([x for x in (base, alias.name) if x])
                            deps |= resolve(sib, index)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    deps |= resolve(node.module, index)
        deps |= referenced_modules(tree, index)
        for dep in deps:
            if dep in all_set and dep not in reachable:
                reachable.add(dep); queue.append(dep)
                parts = Path(dep).parts
                for i in range(1, len(parts)):
                    init = "/".join(parts[:i]) + "/__init__.py"
                    if init in all_set and init not in reachable:
                        reachable.add(init); queue.append(init)

    # A package __init__ with __getattr__ can lazily import any sibling named
    # in an f-string import_module target. Follow those dynamic roots too.
    dyn = re.compile(r'import_module\(\s*f?["\'][^"\']*\{__name__\}\.([A-Za-z_][\w.]*)["\']')
    for init in sorted(f for f in reachable if f.endswith("/__init__.py")):
        text = (ROOT / init).read_text(encoding="utf-8", errors="replace")
        if "__getattr__" not in text:
            continue
        pkg = str(Path(init).parent)
        for mod in dyn.findall(text):
            cand = f"{pkg}/{mod.replace('.', '/')}.py"
            if cand in all_set and cand not in reachable:
                reachable.add(cand)
                queue.append(cand)
    while queue:
        path = queue.pop()
        full = ROOT / path
        if not full.is_file(): continue
        text = full.read_text(encoding="utf-8", errors="replace")
        deps = set()
        try: tree = ast.parse(text)
        except SyntaxError: tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names: deps |= resolve(alias.name, index)
                elif isinstance(node, ast.ImportFrom) and node.level:
                    owner = path[:-3].replace("/", ".") if path.endswith(".py") else path
                    pkgp = owner.split(".")[:-1]
                    base = ".".join(pkgp[:len(pkgp) - (node.level - 1)]) if node.level > 1 else ".".join(pkgp)
                    rel = ".".join([x for x in (base, node.module) if x]) if node.module else base
                    deps |= resolve(rel, index)
                    if not node.module:
                        for alias in node.names:
                            deps |= resolve(".".join([x for x in (base, alias.name) if x]), index)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    deps |= resolve(node.module, index)
        deps |= referenced_modules(tree, index)
        for dep in deps:
            if dep in all_set and dep not in reachable:
                reachable.add(dep); queue.append(dep)

    def protected(p):
        return (Path(p).name in {"__init__.py", "conftest.py"} or p in PROTECTED_NAMES
                or any(p.startswith(x) for x in PROTECTED_PREFIXES))

    keep_text = []
    for p in sorted(reachable | {p for p in files if protected(p)}):
        if (ROOT / p).is_file(): keep_text.append((ROOT / p).read_text(encoding="utf-8", errors="replace"))
    corpus = "\n".join(keep_text)
    for cfg in ("data/user/settings/main.yaml", "data/user/settings/agents.yaml", "pyproject.toml"):
        p = ROOT / cfg
        if p.is_file(): corpus += "\n" + p.read_text(encoding="utf-8", errors="replace")
    for mpath in MANIFESTS.glob("*.json"):
        corpus += "\n" + mpath.read_text(encoding="utf-8", errors="replace")

    # A file imported by ANY tracked file (including another orphan) has an
    # inbound edge and is only possibly-orphan, never definitely-orphan.
    inbound = set()
    for p in files:
        try: tree = ast.parse((ROOT / p).read_text(encoding="utf-8", errors="replace"))
        except (SyntaxError, OSError): continue
        pkg = str(Path(p).parent).replace("/", ".")
        for n in ast.walk(tree):
            targets = []
            if isinstance(n, ast.Import): targets = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                if n.level:
                    parts = pkg.split(".")
                    base = ".".join(parts[:len(parts) - (n.level - 1)]) if n.level > 1 else pkg
                    targets = [".".join(x for x in (base, n.module) if x)] if n.module else [base]
                    if not n.module:
                        targets += [".".join(x for x in (base, a.name) if x) for a in n.names]
                elif n.module: targets = [n.module]
            for m in targets:
                c = m.replace(".", "/") + ".py"
                c2 = m.replace(".", "/") + "/__init__.py"
                if c in all_set: inbound.add(c)
                if c2 in all_set: inbound.add(c2)

    labels = {}
    for p in files:
        if p in reachable:
            labels[p] = "reachable"
        elif protected(p):
            labels[p] = "possibly-orphan (protected infrastructure)"
        else:
            names = module_names(p); stem = Path(p).stem
            if any(n in corpus for n in names) or f'"{stem}"' in corpus or f"'{stem}'" in corpus:
                labels[p] = "possibly-orphan (named by a string reference)"
            elif p in inbound:
                labels[p] = "possibly-orphan (imported by another orphan)"
            else:
                labels[p] = "definitely-orphan"

    def lines(p):
        try: return sum(1 for _ in (ROOT / p).open(encoding="utf-8", errors="replace"))
        except OSError: return 0

    def bucket(p):
        return "/".join(Path(p).parts[:2])

    buckets = defaultdict(lambda: {"files": [], "lines": 0})
    for p in sorted(files):
        if labels[p] == "definitely-orphan":
            buckets[bucket(p)]["files"].append(p); buckets[bucket(p)]["lines"] += lines(p)
    counts = defaultdict(int)
    for v in labels.values(): counts[v.split(" (")[0]] += 1
    return {
        "total_files": len(files), "total_lines": sum(lines(p) for p in files),
        "reachable_files": counts["reachable"], "reachable_lines": sum(lines(p) for p in files if labels[p]=="reachable"),
        "possibly_orphan_files": sum(1 for v in labels.values() if v.startswith("possibly")),
        "definitely_orphan_files": counts["definitely-orphan"],
        "definitely_orphan_lines": sum(lines(p) for p in files if labels[p]=="definitely-orphan"),
        "labels": labels,
        "buckets": {k: {"files": len(v["files"]), "lines": v["lines"], "paths": v["files"]}
                    for k, v in sorted(buckets.items(), key=lambda kv: -kv[1]["lines"])},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true"); ap.add_argument("--bucket")
    ap.add_argument("--labels", action="store_true"); ap.add_argument("--check", action="store_true")
    a = ap.parse_args(); g = analyse()
    if a.bucket:
        print("\n".join(g["buckets"].get(a.bucket, {}).get("paths", []))); return 0
    if a.labels:
        for p, v in sorted(g["labels"].items()): print(f"{v:48s} {p}")
        return 0
    if a.json:
        print(json.dumps(g, indent=2)); return 0
    print(f"tracked python:        {g['total_files']} files / {g['total_lines']} lines")
    print(f"reachable:             {g['reachable_files']} files / {g['reachable_lines']} lines")
    print(f"possibly-orphan:       {g['possibly_orphan_files']} files (kept: string refs / infra / scripts)")
    print(f"definitely-orphan:     {g['definitely_orphan_files']} files / {g['definitely_orphan_lines']} lines")
    print("\ndefinitely-orphan buckets (files / lines):")
    for k, v in g["buckets"].items(): print(f"  {k:34s} {v['files']:5d} / {v['lines']:7d}")
    if a.check:
        index = build_index(tracked_python()); missing = []
        for p in sorted(f for f in tracked_python()):
            try: tree = ast.parse((ROOT / p).read_text(encoding="utf-8", errors="replace"))
            except SyntaxError: continue
            for n in ast.walk(tree):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                       ([n.module] if isinstance(n, ast.ImportFrom) and n.module and not n.level else [])
                for m in mods:
                    if m.startswith(("deeptutor", "deeptutor_cli")) and not any(x == m or x.startswith(m + ".") for x in index):
                        missing.append((p, m))
        for p, m in missing[:30]: print(f"  UNRESOLVED {p}: {m}")
        print(f"unresolved first-party imports: {len(missing)}")
        return 1 if missing else 0
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
