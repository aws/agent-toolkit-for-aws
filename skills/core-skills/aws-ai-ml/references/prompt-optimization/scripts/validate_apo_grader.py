#!/usr/bin/env python3
"""Pre-check an APO grader source file or deployment zip."""

import argparse
import ast
import sys
import zipfile
from pathlib import Path

MAX_SOURCE_BYTES = 1024 * 1024

# Conservative allowlist for APO grader source. Unknown imports fail closed.
ALLOWED_MODULES = {
    "abc",
    "array",
    "ast",
    "base64",
    "bert_score",
    "binascii",
    "bisect",
    "collections",
    "contextlib",
    "copy",
    "csv",
    "dataclasses",
    "datetime",
    "decimal",
    "difflib",
    "editdistance",
    "enum",
    "evaluate",
    "fractions",
    "functools",
    "hashlib",
    "heapq",
    "html",
    "itertools",
    "jiwer",
    "json",
    "logging",
    "math",
    "nltk",
    "numbers",
    "numpy",
    "operator",
    "pandas",
    "random",
    "rapidfuzz",
    "re",
    "regex",
    "rouge_score",
    "sacrebleu",
    "scipy",
    "secrets",
    "sentence_transformers",
    "sklearn",
    "statistics",
    "string",
    "struct",
    "textwrap",
    "time",
    "torch",
    "traceback",
    "transformers",
    "typing",
    "unicodedata",
    "warnings",
    "weakref",
    "zlib",
}

# APO's strict check compares call names for direct and attribute calls.
BLOCKED_CALL_NAMES = {
    "__import__",
    "breakpoint",
    "compile",
    "eval",
    "exec",
    "exit",
    "globals",
    "locals",
    "open",
    "quit",
}

ALLOWED_DIRECT_CALLS = {
    "ArithmeticError",
    "AssertionError",
    "AttributeError",
    "BaseException",
    "ConnectionError",
    "DeprecationWarning",
    "EOFError",
    "Exception",
    "FileNotFoundError",
    "FutureWarning",
    "GeneratorExit",
    "IOError",
    "ImportError",
    "IndexError",
    "KeyError",
    "KeyboardInterrupt",
    "LookupError",
    "MemoryError",
    "NotImplementedError",
    "OSError",
    "OverflowError",
    "PermissionError",
    "RecursionError",
    "RuntimeError",
    "RuntimeWarning",
    "StopIteration",
    "SyntaxError",
    "SyntaxWarning",
    "SystemExit",
    "TimeoutError",
    "TypeError",
    "UnicodeDecodeError",
    "UnicodeEncodeError",
    "UnicodeError",
    "UserWarning",
    "ValueError",
    "Warning",
    "ZeroDivisionError",
    "abs",
    "all",
    "any",
    "bin",
    "bool",
    "bytearray",
    "bytes",
    "callable",
    "chr",
    "complex",
    "dict",
    "divmod",
    "enumerate",
    "filter",
    "float",
    "format",
    "frozenset",
    "hash",
    "hex",
    "id",
    "int",
    "isinstance",
    "issubclass",
    "iter",
    "len",
    "list",
    "map",
    "max",
    "min",
    "next",
    "object",
    "oct",
    "ord",
    "pow",
    "print",
    "range",
    "repr",
    "reversed",
    "round",
    "set",
    "slice",
    "sorted",
    "str",
    "sum",
    "tuple",
    "zip",
}


def _read_source(path: Path):
    errors = []
    if path.suffix == ".py":
        data = path.read_bytes()
    elif path.suffix == ".zip":
        with zipfile.ZipFile(path) as archive:
            files = [name for name in archive.namelist() if not name.endswith("/")]
            if files != ["lambda_function.py"]:
                errors.append(
                    "zip must contain only lambda_function.py; found: "
                    + (", ".join(files) or "no files")
                )
            if "lambda_function.py" not in files:
                return None, errors
            data = archive.read("lambda_function.py")
    else:
        return None, ["path must end in .py or .zip"]

    if len(data) > MAX_SOURCE_BYTES:
        errors.append(f"source exceeds {MAX_SOURCE_BYTES} bytes")
    try:
        return data.decode("utf-8"), errors
    except UnicodeDecodeError:
        return None, errors + ["source must be UTF-8"]


def _top_level_function(tree: ast.Module, name: str):
    matches = [
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name
    ]
    return matches[0] if len(matches) == 1 else None


def _validate_compute_score(function):
    if function is None:
        return ["define exactly one top-level compute_score function"]

    errors = []
    positional = function.args.posonlyargs + function.args.args
    names = [argument.arg for argument in positional]
    if names[:2] != ["preds", "golds"]:
        errors.append("compute_score must start with parameters preds, golds")
    required = len(positional) - len(function.args.defaults)
    if required > 2:
        errors.append("compute_score must not require positional params beyond preds, golds")
    required_kwonly = [
        argument.arg
        for argument, default in zip(function.args.kwonlyargs, function.args.kw_defaults)
        if default is None
    ]
    if required_kwonly:
        errors.append(
            "compute_score must not require keyword-only params: " + ", ".join(required_kwonly)
        )
    if function.args.kwarg is None:
        errors.append("compute_score must accept **kwargs")
    if not ast.get_docstring(function):
        errors.append("compute_score must document its score meaning")
    return errors


def _validate_handler(function):
    if function is None:
        return ["define exactly one top-level lambda_handler function"]
    positional = function.args.posonlyargs + function.args.args
    if len(positional) < 2:
        return ["lambda_handler must accept event and context"]
    return []


def validate_source(source: str):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as error:
        return [f"syntax error: {error}"]

    errors = []
    errors.extend(_validate_compute_score(_top_level_function(tree, "compute_score")))
    errors.extend(_validate_handler(_top_level_function(tree, "lambda_handler")))

    local_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                local_names.add(alias.asname or alias.name.split(".")[0])
                if alias.name.split(".")[0] not in ALLOWED_MODULES:
                    errors.append(f"import is not allowed: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            local_names.update(
                alias.asname or alias.name for alias in node.names if alias.name != "*"
            )
            if not module or module.split(".")[0] not in ALLOWED_MODULES:
                errors.append(f"import is not allowed: {module or '*'}")
            if any(alias.name == "*" for alias in node.names):
                errors.append("wildcard imports are not allowed")

    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        else:
            continue
        if name.startswith("__") and name != "__init__":
            errors.append(f"double-underscore access is not allowed: {name}")

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            name = node.func.id
            if name in BLOCKED_CALL_NAMES:
                errors.append(f"call is not allowed: {name}()")
            elif name not in ALLOWED_DIRECT_CALLS and name not in local_names:
                errors.append(f"direct call is not in the allowlist: {name}()")
        elif isinstance(node.func, ast.Attribute):
            name = node.func.attr
            if name in BLOCKED_CALL_NAMES:
                errors.append(f"call is not allowed: {name}()")
        else:
            errors.append("call target must be a named function or method")

    return sorted(set(errors))


def validate_path(path: Path):
    try:
        source, errors = _read_source(path)
    except (OSError, zipfile.BadZipFile) as error:
        return [f"cannot read {path}: {error}"]
    if source is not None:
        errors.extend(validate_source(source))
    return sorted(set(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="grader Python source or deployment zip")
    args = parser.parse_args()
    errors = validate_path(args.path)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print(f"OK: {args.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
