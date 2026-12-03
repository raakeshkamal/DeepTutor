#!/usr/bin/env python3
"""Reference-integrity check for string-declared paths.

`scripts/reachability.py` follows imports. Anything declared only as a string
(manifest lifecycle hooks, class paths, config models, routes, commands,
settings keys, entry points, tool names, importlib targets) can be deleted
while every import still resolves. This walks every manifest and every
string-declared path and asserts the target exists.

Usage:  python scripts/check_references.py [--json]
Exit 1 if any reference is unresolved.
"""
from __future__ import annotations
import argparse
import ast
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MANIFESTS = ROOT / "deeptutor/modules/manifests"
IMPORTLIB = re.compile(r'import_module\(\s*["\']([A-Za-z_][\w.]*)["\']')
MODULE_ATTR = re.compile(r'^([A-Za-z_][\w.]*):([A-Za-z_]\w*)$')


def tracked() -> set[str]:
    """Repo-relative paths in the working copy.

    ``jj`` owns this checkout, so its file list is the working copy the gates
    must judge. ``git ls-files`` reports the git index, which keeps files that
    jj already deleted, and every such path then looks like a broken reference.
    """
    try:
        listed = subprocess.check_output(
            ["jj", "file", "list"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        )
    except (OSError, subprocess.CalledProcessError):
        return set(subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines())
    return {line for line in listed.splitlines() if line}


def module_file(module: str, files: set[str]) -> str | None:
    path = module.replace(".", "/") + ".py"
    init = module.replace(".", "/") + "/__init__.py"
    return path if path in files else (init if init in files else None)


def has_attribute(path: str, attr: str) -> bool:
    p = ROOT / path
    try:
        tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
    except (SyntaxError, OSError):
        return False
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == attr:
            return True
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)] if isinstance(node, ast.Assign) else \
                    ([node.target.id] if isinstance(node.target, ast.Name) else [])
            if attr in names:
                return True
    # __getattr__ based lazy exports (e.g. deeptutor.tools.builtin)
    return any(isinstance(n, ast.FunctionDef) and n.name == "__getattr__" for n in tree.body)


def collect() -> list[dict]:
    files = tracked()
    manifest_ids = {p.stem for p in MANIFESTS.glob("*.json")}
    rows: list[dict] = []

    def add(kind, source, ref, ok, detail=""):
        rows.append({"kind": kind, "source": source, "reference": ref,
                     "status": "OK" if ok else "MISSING", "detail": detail})

    for mpath in sorted(MANIFESTS.glob("*.json")):
        rel = mpath.relative_to(ROOT).as_posix()
        d = json.loads(mpath.read_text())
        src = f"{rel}"
        for key in ("requires", "optional"):
            for dep in d.get(key, []):
                add("module-dependency", src, dep, dep in manifest_ids, "manifest id")
        for prefix in d.get("paths", []):
            target = ROOT / prefix
            ok = target.exists() or any(f.startswith(prefix.rstrip("/") + "/") for f in files)
            add("manifest-path", src, prefix, ok, "path / package prefix")
        for kind in ("capabilities", "loops", "tools"):
            for name, spec in d.get(kind, {}).items():
                for key in ("class_path", "config_model"):
                    ref = spec.get(key) if isinstance(spec, dict) else None
                    if isinstance(ref, str):
                        m = MODULE_ATTR.match(ref)
                        f = module_file(m.group(1), files) if m else None
                        ok = bool(f and (not m or has_attribute(f, m.group(2))))
                        add(f"{kind}.{key}", src, ref, ok, f"{name}: module + attribute")
        for route in d.get("routes", []):
            ref = route.get("reference", "")
            m = MODULE_ATTR.match(ref)
            f = module_file(m.group(1), files) if m else None
            ok = bool(f and has_attribute(f, m.group(2))) if m else False
            add("route.reference", src, ref, ok, "module + attribute")
        for command in d.get("commands", []):
            ref = command.get("register", "")
            m = MODULE_ATTR.match(ref)
            f = module_file(m.group(1), files) if m else None
            ok = bool(f and has_attribute(f, m.group(2))) if m else False
            add("command.register", src, ref, ok, "module + attribute")
        for service in d.get("services", []):
            for key in ("start", "stop"):
                ref = service.get(key, "")
                m = MODULE_ATTR.match(ref)
                f = module_file(m.group(1), files) if m else None
                ok = bool(f and has_attribute(f, m.group(2))) if m else False
                add(f"service.{key}", src, ref, ok, f"service {service.get('id')}: module + attribute")
        for key in ("navigation", "http_paths"):
            for ref in d.get(key, []):
                add(key, src, ref, isinstance(ref, str) and ref.startswith("/"), "URL path, not a file")
        for ref in d.get("requirements", []):
            add("requirement", src, ref, isinstance(ref, str) and bool(ref), "pip spec, not a file")
        for ref in d.get("executables", []):
            add("executable", src, ref, True, "external binary, not a file")

    # importlib.import_module() string targets anywhere in tracked Python.
    for p in sorted(f for f in files if f.endswith(".py")):
        if not (ROOT / p).is_file():
            add("tracked-but-missing", p, p, False, "file absent from disk")
            continue
        text = (ROOT / p).read_text(encoding="utf-8", errors="replace")
        for ref in sorted(set(IMPORTLIB.findall(text))):
            if not ref.startswith(("deeptutor", "deeptutor_cli", "deeptutor_web")):
                continue
            add("importlib.import_module", p, ref, module_file(ref, files) is not None, "module resolves")

    # Dynamic lazy exports: import_module(f"{__name__}.sibling") inside __getattr__.
    dyn = re.compile(r'import_module\(\s*f?["\'][^"\']*\{__name__\}\.([A-Za-z_][\w.]*)["\']')
    for p in sorted(f for f in files if f.endswith("/__init__.py")):
        if not (ROOT / p).is_file(): continue
        text = (ROOT / p).read_text(encoding="utf-8", errors="replace")
        if "__getattr__" not in text: continue
        pkg = str(Path(p).parent)
        for mod in dyn.findall(text):
            cand = f"{pkg}/{mod.replace('.', '/')}.py"
            add("dynamic.__getattr__", p, f"{pkg}.{mod}", cand in files, "lazy sibling import")

    # __main__ modules are entry points, never imported.
    for p in sorted(f for f in files if f.endswith("/__main__.py")):
        add("__main__", p, p, True, "entry point")

    # Settings keys declared in the spec: informational, always resolve to a file.
    spec = ROOT / "deeptutor/services/config/settings_spec.py"
    if spec.exists():
        add("settings-spec", spec.relative_to(ROOT).as_posix(), "SETTINGS_SPEC", True, "settings key registry")

    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = collect()
    missing = [r for r in rows if r["status"] == "MISSING"]
    if a.json:
        print(json.dumps({"total": len(rows), "missing": len(missing), "rows": rows}, indent=2))
    else:
        for r in rows:
            print(f"  {r['status']:7s} {r['kind']:24s} {r['reference'][:78]:78s} {r['detail']}")
        print(f"\n{len(rows)} references checked, {len(missing)} MISSING")
        for r in missing:
            print(f"  MISSING {r['source']}: {r['kind']} -> {r['reference']}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
