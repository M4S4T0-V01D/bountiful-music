"""Repository audit: import graph, cycles, duplicate functions, entry points, sys.path edits, Tk reach, test reach.

    python -I tools/audit.py [--json out.json]

Static (AST only, nothing is imported). Module names are resolved the way the code runs today: bountiful/, renderer/
and renderer/studio/ are on sys.path, so `import build` is bountiful/build.py and `from engine import x` is
renderer/engine. Re-run after each migration phase to compare.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# (directory, prefix): a file d/x/y.py becomes module prefix + "x.y"
SEARCH = [(ROOT / "bountiful", ""), (ROOT / "renderer", ""), (ROOT / "renderer" / "studio", "")]
EXTRA = ["tests", "tools", "scripts"]
SKIP = {"__pycache__", "demos", "data", "presets", "profiles"}


def modules() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for base, prefix in SEARCH:
        for f in sorted(base.rglob("*.py")):
            rel = f.relative_to(base)
            if SKIP & set(rel.parts) or (base.name == "renderer" and rel.parts[0] == "studio"):
                continue
            parts = list(rel.with_suffix("").parts)
            if parts[-1] == "__init__":
                parts.pop()
            if parts:
                out.setdefault(prefix + ".".join(parts), f)
    for d in EXTRA:
        for f in sorted((ROOT / d).glob("*.py")):
            out[f"{d}/{f.stem}"] = f
    return out


def resolve(name: str, mods: dict[str, Path]) -> str | None:
    parts = name.split(".")
    for i in range(len(parts), 0, -1):
        cand = ".".join(parts[:i])
        if cand in mods:
            return cand
    return None


def norm_body(fn: ast.AST) -> str:
    body = ast.Module(body=getattr(fn, "body", []), type_ignores=[])
    return hashlib.sha1(ast.dump(body, annotate_fields=False).encode()).hexdigest()[:12]


def analyse() -> dict:
    mods = modules()
    edges_top: dict[str, set] = defaultdict(set)    # imports at module level
    edges_lazy: dict[str, set] = defaultdict(set)   # imports inside functions
    defs: dict[str, list] = defaultdict(list)       # function name -> [(module, body hash, lines)]
    info: dict[str, dict] = {}
    for m, f in mods.items():
        src = f.read_text(errors="replace")
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            info[m] = {"error": str(e)}
            continue
        rec = {"file": str(f.relative_to(ROOT)), "lines": src.count("\n") + 1, "main": False, "argparse": False,
               "sys_path": 0, "tk": False, "subprocess": False, "external": set()}
        fn_depth: dict[ast.AST, bool] = {}

        def walk(node, in_fn=False):
            for ch in ast.iter_child_nodes(node):
                inner = in_fn or isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) \
                    or isinstance(ch, ast.If) and "__main__" in ast.unparse(ch.test)
                if isinstance(ch, (ast.Import, ast.ImportFrom)):
                    names = []
                    if isinstance(ch, ast.Import):
                        names = [a.name for a in ch.names]
                    elif ch.level == 0 and ch.module:
                        names = [ch.module] + [f"{ch.module}.{a.name}" for a in ch.names]
                    elif ch.level and m.count(".") >= 0:
                        pkg = m.rsplit(".", ch.level)[0] if "." in m else ""
                        base = f"{pkg}.{ch.module}" if ch.module else pkg
                        names = [base] + [f"{base}.{a.name}" for a in ch.names]
                    for n in names:
                        tgt = resolve(n, mods)
                        if tgt and tgt != m:
                            (edges_lazy if in_fn else edges_top)[m].add(tgt)
                        elif not tgt:
                            rec["external"].add(n.split(".")[0])
                        if n.split(".")[0] == "tkinter":
                            rec["tk"] = True
                        if n.split(".")[0] == "subprocess":
                            rec["subprocess"] = True
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) and not in_fn:
                    defs[ch.name].append((m, norm_body(ch), (ch.end_lineno or ch.lineno) - ch.lineno + 1))
                if isinstance(ch, ast.If) and "__main__" in ast.unparse(ch.test):
                    rec["main"] = True
                if isinstance(ch, ast.Call):
                    s = ast.unparse(ch.func)
                    if s in ("sys.path.insert", "sys.path.append"):
                        rec["sys_path"] += 1
                    if s.endswith("ArgumentParser"):
                        rec["argparse"] = True
                walk(ch, inner)

        walk(tree)
        rec["external"] = sorted(rec["external"] - set(sys.stdlib_module_names) - {"__future__"})
        info[m] = rec

    # strongly connected components over module-level imports = import cycles
    index, low, stack, on, sccs, n = {}, {}, [], set(), [], [0]
    sys.setrecursionlimit(10000)

    def strong(v):
        index[v] = low[v] = n[0]; n[0] += 1; stack.append(v); on.add(v)
        for w in edges_top.get(v, ()):
            if w not in index:
                strong(w); low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop(); on.discard(w); comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    for v in mods:
        if v not in index:
            strong(v)

    def reach(start, lazy=True):
        seen, todo = set(), [start]
        while todo:
            v = todo.pop()
            for w in edges_top.get(v, set()) | (edges_lazy.get(v, set()) if lazy else set()):
                if w not in seen:
                    seen.add(w); todo.append(w)
        return seen

    dups = {}
    for name, occ in defs.items():
        files = {o[0] for o in occ}
        if len(files) < 2 or name.startswith("_") and len(files) < 3:
            continue
        by_body = defaultdict(list)
        for mod, h, ln in occ:
            by_body[h].append(mod)
        identical = max(len(v) for v in by_body.values())
        dups[name] = {"files": len(files), "identical_copies": identical, "variants": len(by_body),
                      "lines": max(o[2] for o in occ), "modules": sorted(files)}

    tests = [m for m in mods if m.startswith("tests/")]
    tested = set()
    for t in tests:
        tested |= reach(t)
    daw = reach("daw.main")
    importers = defaultdict(set)
    for a, bs in list(edges_top.items()) + list(edges_lazy.items()):
        for b in bs:
            importers[b].add(a)
    return {
        "modules": {m: {**r, "imports": sorted(edges_top.get(m, ())), "lazy_imports": sorted(edges_lazy.get(m, ())),
                        "imported_by": sorted(importers.get(m, ()))} for m, r in info.items()},
        "cycles": sccs,
        "duplicates": dict(sorted(dups.items(), key=lambda kv: (-kv[1]["files"], kv[0]))),
        "daw_reach": sorted(daw),
        "tk_in_daw": sorted(m for m in daw | {"daw.main"} if info.get(m, {}).get("tk")),
        "tested": sorted(tested),
        "untested": sorted(m for m in mods if "/" not in m and m not in tested),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", help="write the full result here")
    a = ap.parse_args()
    r = analyse()
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=1, default=sorted))
    mods = r["modules"]
    prod = [m for m in mods if "/" not in m]
    print(f"modules {len(prod)} (+{len(mods) - len(prod)} tests/tools/scripts), "
          f"lines {sum(mods[m].get('lines', 0) for m in prod)}")
    print(f"sys.path edits: {sum(v.get('sys_path', 0) for v in mods.values())} in "
          f"{sum(1 for v in mods.values() if v.get('sys_path'))} files")
    print(f"entry points (__main__): {sum(1 for m in prod if mods[m].get('main'))}")
    print(f"import cycles: {len(r['cycles'])}")
    for c in r["cycles"]:
        print("  ", " <-> ".join(c))
    print(f"duplicate function names across files: {len(r['duplicates'])}; identical bodies in >=3 files: "
          f"{sum(1 for d in r['duplicates'].values() if d['identical_copies'] >= 3)}")
    print(f"DAW reaches {len(r['daw_reach'])} modules; tkinter among them: {r['tk_in_daw']}")
    print(f"tested (reachable from tests): {len(r['tested'])}/{len(prod)}")


if __name__ == "__main__":
    main()
