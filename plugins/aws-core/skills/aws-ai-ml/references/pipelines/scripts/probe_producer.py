#!/usr/bin/env python3
"""Probe the installed SageMaker Python SDK for one capability row of the step catalog.

    probe_producer.py <producer_module> <Class.method> <StepClass>
    probe_producer.py <StepClass>

    probe_producer.py sagemaker.train.sft_trainer SFTTrainer.train TrainingStep
    probe_producer.py sagemaker.train.evaluate.genai_evaluator GenAIEvaluator.evaluate JobStep
    probe_producer.py LineageStep

Run it with the Python the SDK is installed in. The probe finds the `sagemaker` package on
that Python's `sys.path` and reads its source files; it imports and runs none of them.
`<producer_module>` is a module or a package, whose submodules are searched when the
package does not export the class. `<Class.method>` is the method that carries
`@runnable_by_pipeline`, qualified with its class, because several classes in one module
share a method name. With only `<StepClass>`, for a producer that captures without the
decorator, the producer probes are skipped. Prints one PASS, FAIL or SETUP line per probe:

- the producer module or package is in the installed SDK
- the method the class resolves to, through its bases as attribute lookup would, carries `@runnable_by_pipeline`
- the step class is defined under `sagemaker.mlops.workflow`
- for `JobStep`, `StepTypeEnum` has the `JOB` member

The producer module must be under the `sagemaker` package; any other module name, or a class or
method that is not a Python identifier, is rejected before any file is read. Outside the SDK, the
probe reads only the source of a class's bases.

It exits 1 if any probe fails. It exits 2, a setup gap rather than a missing capability,
when the SDK is not on this Python's path, a source file cannot be read or parsed, or a
base class cannot be resolved or read from source and the method may come from it, so the
probe could not decide.
"""

import argparse
import ast
import builtins
import re
import sys
from pathlib import Path
from typing import Any, Optional

ROOT_PACKAGE = "sagemaker"
WORKFLOW_PACKAGE = "sagemaker.mlops.workflow"
DECORATOR_MODULE = "sagemaker.core.workflow.pipeline_context"
DECORATOR = "runnable_by_pipeline"
SDK_MODULE = re.compile(r"sagemaker(\.[A-Za-z_][A-Za-z0-9_]*)*")
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
COMPILED_SUFFIXES = (".so", ".pyd")


class SetupGap(Exception):
    """The source could not be read, parsed or resolved, so the probe cannot decide."""


class Module:
    """A located SDK module: its dotted name, its source file (None for a namespace package), its package dirs."""

    def __init__(self, name, source, dirs):
        self.name, self.source, self.dirs = name, source, dirs
        self._tree = None

    @property
    def is_package(self):
        return bool(self.dirs)

    def tree(self):
        if self.source is None:
            return ast.Module(body=[], type_ignores=[])
        if self._tree is None:
            try:
                self._tree = ast.parse(
                    self.source.read_text(encoding="utf-8"), filename=str(self.source)
                )
            except (
                OSError,
                ValueError,
                SyntaxError,
            ) as error:  # ValueError covers UnicodeDecodeError and a NUL byte
                raise SetupGap(
                    f"{self.name} could not be read from {self.source}: {type(error).__name__}: {error}"
                ) from error
        return self._tree


class SDK:
    """The installed `sagemaker` package, located on `sys.path` the way the import system would find it."""

    def __init__(self, path_entries):
        self._modules = {}
        self._path_dirs = [Path(entry or ".") for entry in path_entries]
        self._modules[ROOT_PACKAGE] = self._find_in(ROOT_PACKAGE, self._path_dirs)

    @property
    def installed(self):
        return self._modules[ROOT_PACKAGE] is not None

    @staticmethod
    def _find_in(name, dirs):
        """The Module `name` names inside `dirs`: a regular package or module wins, else a namespace package."""
        leaf = name.rpartition(".")[2]
        portions = []
        for directory in dirs:
            package = directory / leaf
            try:
                if (package / "__init__.py").is_file():
                    return Module(name, package / "__init__.py", [package])
                if (directory / f"{leaf}.py").is_file():
                    return Module(name, directory / f"{leaf}.py", [])
                compiled = [
                    path for path in directory.glob(f"{leaf}.*") if path.suffix in COMPILED_SUFFIXES
                ]
                is_portion = package.is_dir()
            except OSError as error:
                raise SetupGap(
                    f"{name} could not be located in {directory}: {type(error).__name__}: {error}"
                ) from error
            if compiled:
                raise SetupGap(
                    f"{name} is compiled ({compiled[0].name}), so its source cannot be read"
                )
            if is_portion:
                portions.append(package)
        return Module(name, None, portions) if portions else None

    def module(self, name):
        """The Module for `name` on this Python's path, or None when there is no such module.

        Modules outside the `sagemaker` package are read only to follow a class's bases.
        """
        if not DOTTED.fullmatch(name):
            raise ValueError(f"{name} is not a module name")
        if name not in self._modules:
            parent_name, _, _ = name.rpartition(".")
            if parent_name:
                parent = self.module(parent_name)
                found = (
                    self._find_in(name, parent.dirs)
                    if parent is not None and parent.is_package
                    else None
                )
            else:
                found = self._find_in(name, self._path_dirs)
            self._modules[name] = found
        return self._modules[name]

    def submodules(self, package):
        """Names of the modules, compiled modules and regular subpackages directly inside `package`, sorted."""
        names = set()
        for directory in package.dirs:
            try:
                for entry in directory.iterdir():
                    stem = entry.name.split(".", 1)[0]
                    source_like = entry.suffix in (".py", *COMPILED_SUFFIXES)
                    if source_like and stem != "__init__" and IDENTIFIER.fullmatch(stem):
                        names.add(stem)
                    elif (
                        entry.is_dir()
                        and (entry / "__init__.py").is_file()
                        and IDENTIFIER.fullmatch(entry.name)
                    ):
                        names.add(entry.name)
            except OSError as error:
                raise SetupGap(
                    f"{package.name} could not be listed at {directory}: {type(error).__name__}: {error}"
                ) from error
        return [f"{package.name}.{name}" for name in sorted(names)]


# A resolved name is one of:
#   ("def", module_name, node)   a class or function defined in an SDK module
#   ("module", module_name)      an SDK module
#   ("external", dotted_name)    something outside the sagemaker package, read only to follow a base class
#   ("opaque", where)            bound by an expression the source alone cannot evaluate


def _absolute(module, node):
    """The absolute module name an ImportFrom node refers to."""
    if not node.level:
        return node.module or ""
    package = module.name if module.is_package else module.name.rpartition(".")[0]
    parts = package.split(".")
    base = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
    return ".".join(base + ([node.module] if node.module else []))


def _bindings(module):
    """The last top-level binding of each name in `module`, plus its star-import targets in order."""
    bound: dict[str, tuple[Any, ...]] = {}
    stars = []
    for stmt in module.tree().body:
        if isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            bound[stmt.name] = ("def", stmt)
        elif isinstance(stmt, ast.ImportFrom):
            target = _absolute(module, stmt)
            for alias in stmt.names:
                if alias.name == "*":
                    stars.append(target)
                else:
                    bound[alias.asname or alias.name] = ("from", target, alias.name)
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                if alias.asname:
                    bound[alias.asname] = ("import", alias.name)
                else:
                    top = alias.name.partition(".")[0]
                    bound[top] = ("import", top)
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            if isinstance(stmt, ast.AnnAssign) and stmt.value is None:
                continue  # an annotation alone binds no name
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for target in targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        bound[name.id] = ("opaque",)
    return bound, stars


def _in_sdk(dotted):
    return dotted == ROOT_PACKAGE or dotted.startswith(ROOT_PACKAGE + ".")


def resolve_module(sdk, dotted):
    """("module", name) for an SDK module, ("external", name) outside the SDK, or None when the SDK lacks it."""
    if not _in_sdk(dotted):
        return ("external", dotted)
    return ("module", dotted) if sdk.module(dotted) is not None else None


def resolve_name(sdk, module_name, name, seen=None):
    """What `name` refers to at the top level of SDK module `module_name`, or None when nothing binds it."""
    seen = set() if seen is None else seen
    if (module_name, name) in seen:
        raise SetupGap(f"{module_name}.{name} is re-exported in a cycle")
    seen.add((module_name, name))
    module = sdk.module(module_name)
    if module is None:
        return None
    bound, stars = _bindings(module)
    binding = bound.get(name)
    if binding is None:
        for target in reversed(stars):
            if not _in_sdk(target):
                return ("opaque", f"{module_name} star-imports {target}")
            found = resolve_name(sdk, target, name, seen)
            if found is not None:
                return found
        if module.is_package:
            return resolve_module(sdk, f"{module_name}.{name}")
        return None
    kind = binding[0]
    if kind == "def":
        return ("def", module_name, binding[1])
    if kind == "import":
        return resolve_module(sdk, binding[1])
    if kind == "from":
        target, attribute = binding[1], binding[2]
        if not _in_sdk(target):
            return ("external", f"{target}.{attribute}")
        if sdk.module(target) is None:
            raise SetupGap(
                f"{module_name} imports {attribute} from {target}, which is not in the installed SDK"
            )
        found = resolve_name(sdk, target, attribute, seen)
        if found is None:
            raise SetupGap(
                f"{module_name} imports {attribute} from {target}, which does not define it"
            )
        return found
    return ("opaque", f"{module_name}.{name} is assigned, not defined")


def resolve_expr(sdk, module_name, expr):
    """What a Name or dotted Attribute expression in `module_name` refers to."""
    if isinstance(expr, ast.Name):
        found = resolve_name(sdk, module_name, expr.id)
        if found is None and hasattr(builtins, expr.id):
            return ("external", f"builtins.{expr.id}")
        return found
    if isinstance(expr, ast.Attribute):
        owner = resolve_expr(sdk, module_name, expr.value)
        if owner is None:
            return None
        if owner[0] == "module":
            found = resolve_name(sdk, owner[1], expr.attr)
            if found is None:
                raise SetupGap(f"{owner[1]} has no {expr.attr}")
            return found
        if owner[0] == "external":
            return ("external", f"{owner[1]}.{expr.attr}")
        return ("opaque", f"{ast.unparse(expr)} is an attribute of a class")
    if isinstance(expr, ast.Subscript):
        return resolve_expr(sdk, module_name, expr.value)
    return ("opaque", f"{ast.unparse(expr)} is computed at import time")


def find_class(sdk, package_name, class_name):
    """(module name, ClassDef) for `class_name` exported by the package or one of its submodules.

    Returns (None, None) when no module defines it. Raises SetupGap when it was not found
    and a module could not be read, since the class may sit in that module.
    """
    gaps = []
    pending = [package_name]
    while pending:
        name = pending.pop(0)
        try:
            found = resolve_name(sdk, name, class_name)
            module = sdk.module(name)
        except SetupGap as gap:
            gaps.append(str(gap))
            continue
        if found is not None and found[0] == "def" and isinstance(found[2], ast.ClassDef):
            return found[1], found[2]
        if module is not None and module.is_package:
            try:
                pending.extend(sdk.submodules(module))
            except SetupGap as gap:
                gaps.append(str(gap))
    if gaps:
        raise SetupGap("; ".join(gaps))
    return None, None


def mro(sdk, module_name, node, stack=()):
    """The class's method resolution order.

    Entries are ("def", module, ClassDef) for a class read from source, ("builtin", name) for a builtin
    class other than `object`, and ("external", name) for a base outside the SDK whose source cannot be read.
    """
    key = (module_name, node.name)
    if key in stack:
        raise SetupGap(f"{module_name}.{node.name} inherits from itself")
    linearizations = []
    for base in node.bases:
        found = resolve_expr(sdk, module_name, base)
        label = f"{module_name}.{node.name} base {ast.unparse(base)}"
        if found is None:
            raise SetupGap(f"{label} is not defined in the installed SDK")
        if found[0] == "opaque":
            raise SetupGap(f"{label} cannot be resolved from the source: {found[1]}")
        if found[0] == "module":
            raise SetupGap(f"{label} is a module, not a class")
        if found[0] == "external":
            if found[1] != "builtins.object":
                linearizations.append(_external_mro(sdk, found[1], stack + (key,)))
            continue
        if not isinstance(found[2], ast.ClassDef):
            raise SetupGap(f"{label} is a function, not a class")
        linearizations.append(mro(sdk, found[1], found[2], stack + (key,)))
    return [("def", module_name, node)] + _c3_merge(linearizations, node)


def _external_mro(sdk, dotted, stack):
    """The MRO of a base outside the SDK, read from its source when that is possible."""
    module_name, _, class_name = dotted.rpartition(".")
    if module_name == "builtins":
        return [("builtin", dotted)]
    try:
        found = (
            resolve_name(sdk, module_name, class_name)
            if module_name and sdk.module(module_name)
            else None
        )
        if found and found[0] == "def" and isinstance(found[2], ast.ClassDef):
            return mro(sdk, found[1], found[2], stack)
    except SetupGap:
        pass
    return [("external", dotted)]


def _identity(entry):
    return (
        (entry[0], entry[1]) if entry[0] in ("external", "builtin") else (entry[1], entry[2].name)
    )


def _c3_merge(linearizations, node):
    """C3 merge of the bases' linearizations and the base list, as Python orders a class's MRO."""
    sequences = [list(seq) for seq in linearizations] + [[seq[0] for seq in linearizations]]
    result = []
    while any(sequences):
        for seq in sequences:
            if seq and not any(
                _identity(seq[0]) in map(_identity, other[1:]) for other in sequences
            ):
                head = seq[0]
                break
        else:
            raise SetupGap(f"{node.name} has no consistent method resolution order")
        result.append(head)
        sequences = [
            [entry for entry in seq if _identity(entry) != _identity(head)] for seq in sequences
        ]
    return result


def _class_members(node):
    """name -> ("method", FunctionDef) or ("value", expr) for what the class body binds."""
    members: dict[str, tuple[Any, ...]] = {}
    for stmt in node.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            members[stmt.name] = ("method", stmt)
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    members[target.id] = ("value", stmt.value)
        elif (
            isinstance(stmt, ast.AnnAssign)
            and stmt.value is not None
            and isinstance(stmt.target, ast.Name)
        ):
            members[stmt.target.id] = ("value", stmt.value)
    return members


def _is_the_decorator(sdk, found):
    """True when `found` is the definition `pipeline_context.runnable_by_pipeline` resolves to, wherever it lives."""
    if not found or found[0] != "def":
        return False
    target = resolve_name(sdk, DECORATOR_MODULE, DECORATOR)
    return (
        bool(target)
        and target[0] == "def"
        and (found[1], found[2].name) == (target[1], target[2].name)
    )


def method_owner(order, method_name):
    """(entry, member, shadowing) for the first class in the MRO known to bind `method_name`, else None.

    `shadowing` names the unreadable bases that come first, any of which may define the method instead.
    """
    shadowing = []
    for entry in order:
        if entry[0] == "external":
            shadowing.append(entry[1])
            continue
        if entry[0] == "builtin":
            if hasattr(getattr(builtins, entry[1].rpartition(".")[2]), method_name):
                return entry, ("builtin",), shadowing
            continue
        member = _class_members(entry[2]).get(method_name)
        if member is not None:
            return entry, member, shadowing
    return None


def _where(entry):
    return entry[1] if entry[0] == "builtin" else f"{entry[1]}.{entry[2].name}"


def is_decorated(sdk, module_name, function):
    """True when one of the function's decorators is the SDK's `runnable_by_pipeline`.

    Raises SetupGap when none matches and a decorator name could not be resolved, since it may be that one.
    """
    unresolved = []
    for decorator in function.decorator_list:
        # A call form such as `@factory(...)` is never the capture decorator, which takes the function itself,
        # but an unresolvable factory may apply it, so it is resolved like a plain name.
        expr = decorator.func if isinstance(decorator, ast.Call) else decorator
        if not isinstance(expr, (ast.Name, ast.Attribute)):
            unresolved.append(ast.unparse(decorator))
            continue
        found = resolve_expr(sdk, module_name, expr)
        if expr is decorator and _is_the_decorator(sdk, found):
            return True
        if found is None or found[0] == "opaque":
            unresolved.append(ast.unparse(expr))
    if unresolved:
        raise SetupGap(
            f"decorator {', '.join(unresolved)} on {function.name} in {module_name} cannot be resolved"
        )
    return False


def member_decorated(sdk, module_name, cls, member, seen=()):
    """True when a class member is a method carrying the capture decorator, or is bound to one.

    A value is decorated when it is `runnable_by_pipeline(...)` itself or names a decorated function.
    A call to a wrapper that resolves to another definition is not; one whose callable cannot be resolved
    raises SetupGap, since it may apply the decorator.
    """
    if member[0] == "method":
        return is_decorated(sdk, module_name, member[1])
    value = member[1]
    if isinstance(value, ast.Call):
        func = value.func
        if isinstance(func, (ast.Name, ast.Attribute)):
            found = resolve_expr(sdk, module_name, func)
        else:
            found = ("opaque", f"{ast.unparse(func)} is computed at import time")
        if found is None or found[0] == "opaque":
            reason = found[1] if found else "it is not defined"
            raise SetupGap(
                f"{cls.name} binds a call to {ast.unparse(func)}, which cannot be resolved: {reason}"
            )
        return _is_the_decorator(sdk, found)
    if isinstance(value, ast.Name) and value.id not in seen:
        sibling = _class_members(cls).get(value.id)
        if sibling is not None:
            return member_decorated(sdk, module_name, cls, sibling, seen + (value.id,))
    if isinstance(value, (ast.Name, ast.Attribute)):
        found = resolve_expr(sdk, module_name, value)
        if found is None or found[0] == "opaque":
            reason = found[1] if found else "it is not defined"
            raise SetupGap(
                f"{cls.name} binds {ast.unparse(value)}, which cannot be resolved: {reason}"
            )
        if found[0] == "def" and isinstance(found[2], (ast.FunctionDef, ast.AsyncFunctionDef)):
            return is_decorated(sdk, found[1], found[2])
    return False


def decorator_defined(sdk):
    """Raise SetupGap unless the installed SDK defines the capture decorator."""
    found = resolve_name(sdk, DECORATOR_MODULE, DECORATOR)
    if found is None or found[0] != "def" or not isinstance(found[2], ast.FunctionDef):
        raise SetupGap(f"{DECORATOR_MODULE}.{DECORATOR} is not in the installed SDK")


def decorated_methods(sdk, order):
    """Names whose definition the class resolves to, through its MRO, carry the capture decorator."""
    names = set()
    for entry in order:
        if entry[0] == "def":
            names.update(_class_members(entry[2]))
    found = []
    for name in sorted(names):
        owner = method_owner(order, name)
        if owner is None:
            continue
        entry, member, _ = owner
        if entry[0] == "builtin":
            continue
        try:
            if member_decorated(sdk, entry[1], entry[2], member):
                found.append(name)
        except SetupGap:
            continue  # this list only hints at alternatives; an undecidable one is left out
    return found


def producer_probes(sdk, module, method):
    """(ok, label, detail) for the producer module and its decorated method."""
    class_name, _, method_name = method.rpartition(".")
    if not class_name:
        return [
            (False, "producer decorated", f"qualify {method} with its class, as Class.{method}")
        ]
    try:
        located = sdk.module(module)
    except SetupGap as gap:
        return [
            (None, "producer module", str(gap)),
            (None, "producer decorated", f"{method} not checked, module could not be read"),
        ]
    if located is None:
        return [
            (False, "producer module", f"{module} is not in the installed SDK"),
            (False, "producer decorated", f"{method} not checked, module missing"),
        ]
    results = [(True, "producer module", f"{module} is in the installed SDK")]
    try:
        home, cls = find_class(sdk, module, class_name)
        if cls is None:
            return results + [(False, "producer decorated", f"no class {class_name} in {module}")]
        decorator_defined(sdk)
        order = mro(sdk, home, cls)
        owner = method_owner(order, method_name)
        unread = [entry[1] for entry in order if entry[0] == "external"]
        if owner is None:
            if unread:
                raise SetupGap(
                    f"no class read from source defines {method_name}, and {class_name} inherits from "
                    f"{', '.join(unread)}, whose source cannot be read, so it may define {method_name}"
                )
            return results + [
                (
                    False,
                    "producer decorated",
                    f"no method {method_name} on {class_name} or its bases",
                )
            ]
        entry, member, shadowing = owner
        where = _where(entry)
        if shadowing:
            raise SetupGap(
                f"{class_name} inherits from {', '.join(shadowing)}, whose source cannot be read, "
                f"ahead of {where}, so that base may define {method_name} instead"
            )
        if entry[0] != "builtin" and member_decorated(sdk, entry[1], entry[2], member):
            return results + [
                (True, "producer decorated", f"{method} carries @{DECORATOR} on {where}")
            ]
        others = ", ".join(decorated_methods(sdk, order)) or "none"
    except SetupGap as gap:
        return results + [(None, "producer decorated", f"{method} not checked: {gap}")]
    return results + [
        (
            False,
            "producer decorated",
            f"{method} lacks @{DECORATOR} on {where}. Decorated there: {others}",
        )
    ]


def step_class_probes(sdk, step_class):
    """(ok, label, detail) for the step class and, for JobStep, the enum member."""
    results: list[tuple[Optional[bool], str, str]]
    home: Optional[str]
    gap_text: Optional[str]
    try:
        home, cls = find_class(sdk, WORKFLOW_PACKAGE, step_class)
    except SetupGap as gap:
        home, cls, gap_text = None, None, str(gap)
    else:
        gap_text = None
    if cls is not None:
        results = [(True, "step class", f"class {step_class} in {home}")]
    elif gap_text:
        results = [
            (
                None,
                "step class",
                f"no class {step_class} found under {WORKFLOW_PACKAGE}; {gap_text}",
            )
        ]
    else:
        results = [(False, "step class", f"no class {step_class} under {WORKFLOW_PACKAGE}")]

    if step_class == "JobStep":
        try:
            home, enum = find_class(sdk, WORKFLOW_PACKAGE, "StepTypeEnum")
        except SetupGap as gap:
            results.append((None, "StepTypeEnum.JOB", f"not checked: {gap}"))
            return results
        if enum is not None and "JOB" in _class_members(enum):
            results.append((True, "StepTypeEnum.JOB", f"present in {home}"))
        else:
            results.append((False, "StepTypeEnum.JOB", f"absent from {WORKFLOW_PACKAGE}"))
    return results


def probe(module, method, step_class):
    """(ok, label, detail) for each probe, in order. ok is None for a setup gap."""
    try:
        sdk = SDK(sys.path)
    except SetupGap as gap:
        return [(None, "SDK", str(gap))]
    if not sdk.installed:
        return [
            (
                None,
                "SDK",
                f"{ROOT_PACKAGE} is not installed in {sys.executable}. Set the SDK up per "
                "sdk-getting-started, then probe again with that Python.",
            )
        ]
    results = [] if module is None else producer_probes(sdk, module, method)
    return results + step_class_probes(sdk, step_class)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "probe",
        nargs="+",
        metavar="ARG",
        help="<producer_module> <Class.method> <StepClass>, or <StepClass> alone",
    )
    args = parser.parse_args(argv)
    if len(args.probe) == 3:
        module, method, step_class = args.probe
    elif len(args.probe) == 1:
        module, method, step_class = None, None, args.probe[0]
    else:
        parser.error("pass <producer_module> <Class.method> <StepClass>, or <StepClass> alone")
    if module is not None and not SDK_MODULE.fullmatch(module):
        parser.error(f"{module} is not a module of the {ROOT_PACKAGE} package")
    names = [step_class] + ([] if method is None else [part for part in method.split(".") if part])
    if not all(IDENTIFIER.fullmatch(name) for name in names):
        parser.error("class and method names must be Python identifiers")
    results = probe(module, method, step_class)
    for ok, label, detail in results:
        print(f"{'SETUP' if ok is None else 'PASS' if ok else 'FAIL'} {label}: {detail}")
    if any(ok is False for ok, _, _ in results):
        return 1
    return 2 if any(ok is None for ok, _, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
