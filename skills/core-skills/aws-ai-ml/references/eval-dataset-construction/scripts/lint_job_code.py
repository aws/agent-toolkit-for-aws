#!/usr/bin/env python3
"""Check job code before it is uploaded: the code artifacts of a synthetic dataset generation
(SDG) job, or a custom code (BYOC) module of a dataset transformation job.

    python3 lint_job_code.py --kind sdg generation.py [verifiers.py]
    python3 lint_job_code.py --kind byoc transform.py

With `--kind sdg` the PATHs together are one job's code artifacts: one module uploaded under
both names, or a `generation.py` and a `verifiers.py` (byte-identical files count once for the
job checks). With `--kind byoc` each PATH is one custom code module. Besides the PATHs, the
script reads one module-list document: for `sdg`, the three fenced lists of § Allowed Modules
of synthetic-dataset-generation/references/execution-environment.md (ENVIRONMENT_DOC); for
`byoc`, the two fenced lists of § Direct BYOC path of
dataset-transformation/references/api-execution-flow.md (TRANSFORMATION_DOC): the modules
custom code imports, then the modules it refuses. It writes nothing.

The module lists are observed on jobs: no API publishes them, and they may change. The lint
copies no module list: it reads the documents, and its one fixed case is `os` (import-os, and
os-call for `byoc`). When a job's error and a document disagree, the job's error decides.

stdout: {"kind", "ok", "files": [{"path", "errors", "warnings"}], "job": {"errors",
"warnings"}}, each finding {"rule", "line", "message"}; `job` holds the findings across the
files of one SDG job, and is empty for `byoc`. Exit 0 with no error (warnings allowed), 1 with
at least one error, 2 on a usage error, a PATH it cannot read, or a module-list document it
cannot read or parse. A file that does not parse is a `syntax` error.

An error blocks the upload. A warning names a construct the service may reject: rewrite your
own code to clear it; code the service generated is never edited, so its warnings are shown
with its sample.

Code artifacts rules (`--kind sdg`):
- import (error): every imported module is in the allow-list of execution-environment.md: its
  top-level module is a listed standard-library or third-party module, and a dotted
  standard-library module is listed itself (`collections.abc`); no relative import.
- import-os (warning): an import of `os` or a submodule of it. `os` imports
  (execution-environment.md § Allowed Modules), but agent-code-jobs.md says to avoid it, so
  join paths with string operations. Never also an `import` error.
- builtin (error): the name `eval`, `exec` or `compile`. nonlocal (error): a `nonlocal`
  statement. Both are rejected by RestrictedPython (execution-environment.md § Restricted
  Builtins).
- class (error): a `class` statement. A module-level class whose `__init__` writes `self._llm`
  fails the job with a SyntaxError (observed),
  and job code never needs a class.
- underscore-target (error): a `for`, comprehension or `with ... as` target other than `_` that
  starts with `_`, which the sandbox rejects (observed).
- augassign-item (warning): an augmented assignment to an item, a slice or an attribute
  (`counts[k] += 1`), which RestrictedPython, the sandbox of execution-environment.md
  § Restricted Builtins, rejects in its default policy.
- entrypoint (error): module-level `prepare_batch(batch_size, generator_llm, input_data)`;
  `generator(auxiliary_datastore, generator_llm)`, or indexed `generator(auxiliary_datastore,
  generator_llm, *, item_index)`; `verify_sample` with 2 or 3 positional parameters. No `*args`,
  `**kwargs`, positional-only parameters or `async`, and no default on `item_index`, the
  indexed-mode marker; a default on a positional parameter is allowed. Across the job's files
  each of the three is defined. The contract:
  synthetic-dataset-generation/references/agent-code-jobs.md § The function contract.
- shared-name (error, job): a module-level name that two files of the job bind differently:
  its bindings in one file, in file order, differ from those in the other, as when one file
  binds it twice and the other once. Both files resolve into one namespace, so one binding
  replaces the other (agent-code-jobs.md § Upload). A name both files bind with the same
  imports or statements, in the same order (a helper copied into both), is not reported, except
  an augmented assignment.
For the entrypoint and shared-name rules, module level includes the bodies of module-level
`if`, `try`, `for`, `while`, `with` and `match` statements, which open no scope of their own.
Underscore-prefixed names in assignments and definitions are allowed, and `__sample_count__`
is not checked: the indexed template sets it through a module constant.

Custom code (BYOC) rules (`--kind byoc`), the restrictions of § Direct BYOC path of
api-execution-flow.md:
- entrypoint (error): exactly one module-level `def transform_dataset(inputs, output_dir)`,
  these two positional parameters and no others.
- underscore-name (error): an identifier other than `_` that starts with `_`, dunders included:
  names, function and argument names, attributes, import aliases, keyword names.
- import (error): a module of the refused list, or a submodule of one.
- import-unlisted (warning): a module in neither list, or a relative import, which the runtime
  may refuse.
- os-call (error): an `os` attribute other than `os.path` and `os.listdir` (`os.makedirs`), by
  attribute (`os` or its `import os as` alias) or `from os import`, which the sandbox refuses at
  run time.
- augassign-item (warning), as for code artifacts.

Each finding names the line of the nearest node that has one, the statement for an import
alias.

Stdlib only.
"""

import argparse
import ast
import json
import re
import sys
from pathlib import Path

_REFERENCES = Path(__file__).resolve().parent / ".." / ".."
ENVIRONMENT_DOC = (
    _REFERENCES / "synthetic-dataset-generation" / "references" / "execution-environment.md"
)
TRANSFORMATION_DOC = _REFERENCES / "dataset-transformation" / "references" / "api-execution-flow.md"
ENTRYPOINTS = ("prepare_batch", "generator", "verify_sample")
SIGNATURES = {
    "prepare_batch": (["batch_size", "generator_llm", "input_data"], ([],)),
    "generator": (["auxiliary_datastore", "generator_llm"], ([], ["item_index"])),
}
BUILTINS = ("eval", "exec", "compile")
BYOC_ENTRYPOINT, BYOC_ARGS = "transform_dataset", ["inputs", "output_dir"]
BYOC_OS_ALLOWED = (
    "path",
    "listdir",
)  # the only os functions the sandbox exposes (api-execution-flow.md § Direct BYOC path)
_MODULE = re.compile(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*")
_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.S)
_TRY = tuple(t for t in (ast.Try, getattr(ast, "TryStar", None)) if t)
_DEF = (ast.FunctionDef, ast.AsyncFunctionDef)
_LOOP = (ast.For, ast.AsyncFor, ast.While)
_WITH = (ast.With, ast.AsyncWith)
_MATCH = getattr(ast, "Match", None)
_NAME_FIELDS = ("id", "name", "arg", "attr", "asname", "module")


class LintError(Exception):
    """A PATH or a module-list document cannot be read."""


def _read_doc(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise LintError(f"cannot read the module-list document {path}: {exc}") from None


def _module_list(block):
    """The module names of a fenced block, or None when it is not a list of module names."""
    names = re.split(r"[\s,]+", block.strip())
    return set(names) if names != [""] and all(_MODULE.fullmatch(m) for m in names) else None


def load_allow_list():
    """(stdlib, third-party, dotted submodules): the three fenced lists of § Allowed Modules."""
    section = _read_doc(ENVIRONMENT_DOC).partition("## Allowed Modules")[2].split("\n## ", 1)[0]
    lists = [_module_list(b) for b in _FENCE.findall(section)]
    if len(lists) != 3 or None in lists:
        raise LintError(
            f"{ENVIRONMENT_DOC}: § Allowed Modules does not hold three fenced lists of modules"
        )
    return tuple(lists)


def load_byoc_modules():
    """(imported, refused): the two fenced lists of modules in § Direct BYOC path."""
    _, found, rest = _read_doc(TRANSFORMATION_DOC).partition("### Direct BYOC path")
    section = re.split(r"\n#{1,6} ", rest, maxsplit=1)[0]
    lists = [m for m in (_module_list(b) for b in _FENCE.findall(section)) if m is not None]
    if not found or len(lists) != 2:
        raise LintError(
            f"{TRANSFORMATION_DOC}: § Direct BYOC path does not hold two fenced lists of modules"
        )
    return tuple(lists)


def _finding(rule, node, message):
    return {"rule": rule, "line": getattr(node, "lineno", None), "message": message}


def _module_level(body):
    """Module-level statements, those inside a module-level `if`, `try`, `for`, `while`, `with`
    or `match` included: none of these opens a scope of its own."""
    for stmt in body:
        yield stmt
        if isinstance(stmt, (ast.If,) + _LOOP):
            yield from _module_level(stmt.body + stmt.orelse)
        elif isinstance(stmt, _WITH):
            yield from _module_level(stmt.body)
        elif isinstance(stmt, _TRY):
            yield from _module_level(
                stmt.body
                + [s for h in stmt.handlers for s in h.body]
                + stmt.orelse
                + stmt.finalbody
            )
        elif _MATCH and isinstance(stmt, _MATCH):
            yield from _module_level([s for case in stmt.cases for s in case.body])


def _defs(tree, names):
    return [s for s in _module_level(tree.body) if isinstance(s, _DEF) and s.name in names]


def _entrypoint_ok(fn):
    a = fn.args
    pos, kw = [x.arg for x in a.args], [x.arg for x in a.kwonlyargs]
    if (
        not isinstance(fn, ast.FunctionDef)
        or getattr(a, "posonlyargs", [])
        or a.vararg
        or a.kwarg
        or any(a.kw_defaults)
    ):
        return False
    if fn.name in SIGNATURES:
        return pos == SIGNATURES[fn.name][0] and kw in SIGNATURES[fn.name][1]
    return len(pos) in (2, 3) and not kw


def _lines(tree):
    """{id(node): its line, else the line of its nearest ancestor that has one}. An import alias
    takes its statement's line, which every Python version gives the same way."""
    lines, stack = {}, [(tree, None)]
    while stack:
        node, line = stack.pop()
        line = line if isinstance(node, ast.alias) else getattr(node, "lineno", line)
        lines[id(node)] = line
        stack.extend((child, line) for child in ast.iter_child_nodes(node))
    return lines


def _augassign_item(node):
    if isinstance(node, ast.AugAssign) and isinstance(node.target, (ast.Subscript, ast.Attribute)):
        return [
            _finding(
                "augassign-item",
                node,
                "augmented assignment to an item or attribute, which "
                "RestrictedPython rejects by default; for a counter in the "
                "datastore use `auxiliary_datastore.atomic_increment(key)`",
            )
        ]
    return []


def _underscore_targets(node):
    """The names other than `_` starting with `_` that a for, comprehension or with statement binds."""
    targets = (
        [node.target]
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension))
        else (
            [i.optional_vars for i in getattr(node, "items", []) if i.optional_vars]
            if isinstance(node, (ast.With, ast.AsyncWith))
            else []
        )
    )
    return [
        n
        for t in targets
        for n in ast.walk(t)
        if isinstance(n, ast.Name) and n.id.startswith("_") and n.id != "_"
    ]


def lint_sdg_file(tree, allowed):
    stdlib, third_party, submodules = allowed
    errors, warnings = [], []
    for node in ast.walk(tree):
        warnings += _augassign_item(node)
        errors += [
            _finding(
                "underscore-target",
                n,
                f"loop or `with` target `{n.id}` starts with `_`, " "which the sandbox rejects",
            )
            for n in _underscore_targets(node)
        ]
        if isinstance(node, ast.ImportFrom) and node.level:
            errors.append(_finding("import", node, "relative imports are not allowed"))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for module in (
                [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module]  # type: ignore[list-item]
            ):
                top = module.split(".")[0]  # type: ignore[union-attr]
                if top == "os":
                    warnings.append(
                        _finding(
                            "import-os",
                            node,
                            f"`{module}`: `os` imports "
                            "(execution-environment.md § Allowed Modules), "
                            "but agent-code-jobs.md says to avoid it",
                        )
                    )
                elif not (top in third_party or module in stdlib or module in submodules):
                    errors.append(
                        _finding(
                            "import",
                            node,
                            f"`{module}` is not an allowed module "
                            "(observed lists; they may change)",
                        )
                    )
        elif isinstance(node, ast.Name) and node.id in BUILTINS:
            errors.append(_finding("builtin", node, f"`{node.id}` is rejected by the sandbox"))
        elif isinstance(node, ast.Nonlocal):
            errors.append(_finding("nonlocal", node, "`nonlocal` is rejected by the sandbox"))
        elif isinstance(node, ast.ClassDef):
            errors.append(
                _finding("class", node, f"class `{node.name}`: job code has no class statement")
            )
    errors += [
        _finding("entrypoint", fn, f"`{fn.name}` does not have an allowed signature")
        for fn in _defs(tree, ENTRYPOINTS)
        if not _entrypoint_ok(fn)
    ]
    return errors, warnings


def _bound_names(tree):
    """{module-level name: [(line, what binds it), ...] in file order}: (module, name) of an
    import, the dump of any other statement, or None for an augmented assignment, which never
    matches. A plain `import a.b` binds `a` to the package `a`, the binding of `import a`."""
    names: dict = {}
    for stmt in _module_level(tree.body):
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for a in stmt.names:
                what = (
                    (None, a.name.split(".")[0])
                    if isinstance(stmt, ast.Import) and not a.asname
                    else (getattr(stmt, "module", None), a.name)
                )
                names.setdefault(a.asname or a.name.split(".")[0], []).append((stmt.lineno, what))
            continue
        binding = None if isinstance(stmt, ast.AugAssign) else ast.dump(stmt)
        targets = (
            [stmt.target]
            if isinstance(stmt, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor))
            else getattr(stmt, "targets", [])
            + [i.optional_vars for i in getattr(stmt, "items", []) if i.optional_vars]
        )
        bound = [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]
        for name in bound + ([stmt.name] if isinstance(stmt, _DEF + (ast.ClassDef,)) else []):
            names.setdefault(name, []).append((stmt.lineno, binding))
    return names


def _first_difference(bindings_a, bindings_b):
    """The index of the first binding that differs between two files' binding lists of one name
    (an augmented assignment always differs), or None when both files bind it the same ways."""
    whats_a, whats_b = [w for _, w in bindings_a], [w for _, w in bindings_b]
    for i, (what_a, what_b) in enumerate(zip(whats_a, whats_b)):
        if what_a is None or what_b is None or what_a != what_b:
            return i
    return None if len(whats_a) == len(whats_b) else min(len(whats_a), len(whats_b))


def lint_sdg_job(parsed, complete):
    """Cross-file findings over the (path, tree) of each distinct file; entrypoints when all parsed."""
    defined = {fn.name for _, tree in parsed for fn in _defs(tree, ENTRYPOINTS)}
    errors = [
        _finding("entrypoint", None, f"no module-level `{name}` in the job's code")
        for name in ENTRYPOINTS
        if complete and name not in defined
    ]
    bound = [(path, _bound_names(tree)) for path, tree in parsed]
    for i, (path_a, names_a) in enumerate(bound):
        for path_b, names_b in bound[i + 1 :]:
            for name in sorted(set(names_a) & set(names_b)):
                k = _first_difference(names_a[name], names_b[name])
                if k is not None:
                    line_a = names_a[name][min(k, len(names_a[name]) - 1)][0]
                    line_b = names_b[name][min(k, len(names_b[name]) - 1)][0]
                    errors.append(
                        {
                            "rule": "shared-name",
                            "line": line_b,
                            "message": f"`{name}` is bound differently in {path_a}:{line_a} and "
                            f"{path_b}:{line_b}, which share one namespace",
                        }
                    )
    return {"errors": errors, "warnings": []}


def lint_byoc_file(tree, modules):
    imported, refused = modules
    defs = _defs(tree, (BYOC_ENTRYPOINT,))
    errors = [
        _finding("entrypoint", fn, f"`{BYOC_ENTRYPOINT}` must take exactly (inputs, output_dir)")
        for fn in defs
        if not isinstance(fn, ast.FunctionDef)
        or getattr(fn.args, "posonlyargs", [])
        or fn.args.vararg
        or fn.args.kwonlyargs
        or fn.args.kwarg
        or [x.arg for x in fn.args.args] != BYOC_ARGS
    ]
    if len(defs) != 1:
        errors.append(
            _finding(
                "entrypoint",
                defs[1] if defs else None,
                f"{len(defs)} module-level `{BYOC_ENTRYPOINT}` definitions; exactly one is required",
            )
        )
    lines, warnings = _lines(tree), []
    # The names `os` is bound to: `import os` and `import os.path` bind `os`, `import os as o` binds `o`.
    os_names = {"os"} | {
        a.asname
        for n in ast.walk(tree)
        if isinstance(n, ast.Import)
        for a in n.names
        if a.name == "os" and a.asname
    }
    for node in ast.walk(tree):
        values = [getattr(node, f, None) for f in _NAME_FIELDS]
        values += node.names if isinstance(node, (ast.Global, ast.Nonlocal)) else []
        errors += [
            {
                "rule": "underscore-name",
                "line": lines[id(node)],
                "message": f"`{name}` starts with `_`",
            }
            for v in values
            if isinstance(v, str)
            for name in v.split(".")
            if name.startswith("_") and name != "_"
        ]
        if isinstance(node, ast.ImportFrom) and node.level:
            warnings.append(
                _finding("import-unlisted", node, "a relative import has no module to load")
            )
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for module in (
                [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module]  # type: ignore[list-item]
            ):
                top = module.split(".")[0]  # type: ignore[union-attr]
                if top in refused:
                    errors.append(_finding("import", node, f"`{module}` is refused in custom code"))
                elif top not in imported:
                    warnings.append(
                        _finding(
                            "import-unlisted",
                            node,
                            f"`{module}` is not among the modules custom code imports "
                            "(observed lists; they may change)",
                        )
                    )
        warnings += _augassign_item(node)
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in os_names
            and node.attr not in BYOC_OS_ALLOWED
        ):
            errors.append(
                _finding("os-call", node, f"`os.{node.attr}` is restricted in custom code")
            )
        elif (
            isinstance(node, ast.ImportFrom) and node.module == "os" and not node.level
        ):  # not a local `.os`
            errors += [
                _finding("os-call", node, f"`os.{a.name}` is restricted in custom code")
                for a in node.names
                if a.name not in BYOC_OS_ALLOWED
            ]
    return errors, warnings


def lint(kind, sources, allowed):
    """The report for `sources`, a list of (path, bytes). `allowed` is load_allow_list() for
    `sdg` and load_byoc_modules() for `byoc`."""
    files, parsed, seen = [], [], set()
    for path, data in sources:
        try:
            tree = ast.parse(data, filename=path)
        except (SyntaxError, ValueError) as exc:
            files.append(
                {
                    "path": path,
                    "warnings": [],
                    "errors": [
                        {
                            "rule": "syntax",
                            "line": getattr(exc, "lineno", None),
                            "message": getattr(exc, "msg", str(exc)),
                        }
                    ],
                }
            )
            continue
        errors, warnings = (
            lint_sdg_file(tree, allowed) if kind == "sdg" else lint_byoc_file(tree, allowed)
        )
        files.append({"path": path, "errors": errors, "warnings": warnings})
        if data not in seen:
            seen.add(data)
            parsed.append((path, tree))
    complete = len(seen) == len({data for _, data in sources})
    job = lint_sdg_job(parsed, complete) if kind == "sdg" else {"errors": [], "warnings": []}
    ok = not job["errors"] and not any(f["errors"] for f in files)
    return {"kind": kind, "ok": ok, "files": files, "job": job}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--kind",
        required=True,
        choices=("sdg", "byoc"),
        help="sdg: the PATHs are one SDG job's code artifacts; byoc: each PATH is one custom code module",
    )
    parser.add_argument("paths", nargs="+", metavar="PATH")
    args = parser.parse_args(argv)
    try:
        allowed = load_allow_list() if args.kind == "sdg" else load_byoc_modules()
        sources = []
        for path in args.paths:
            try:
                sources.append((path, Path(path).read_bytes()))
            except OSError as exc:
                raise LintError(f"cannot read {path}: {exc.strerror or exc}") from None
    except LintError as exc:
        print(f"lint_job_code: {exc}", file=sys.stderr)
        return 2
    report = lint(args.kind, sources, allowed)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
