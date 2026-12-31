"""Smoke-test a custom aggregation's aggregator against a single-pass check before it is uploaded.

Usage (Python 3.10 or later; no AWS call, nothing written):

    python3 validate_aggregator.py --aggregator <aggregator.py> --samples <samples.jsonl> \
        --single-pass <aggregator_single_pass.py> [--expect-metrics "<every metric name>"]

The batched aggregator (`init` / `update` / `compute`) is hard to confirm by reading, so every
check here compares it with something simpler: the same metrics computed by `single_pass(samples)`
over all of the samples at once, and its own result over other batch sizes and another order. The
aggregator and the single-pass check are each run as their own process, over the samples on
standard input, and what each prints is what is compared, so nothing authored runs in this process
and every run starts from the samples it is given, as the service's single run in the sandbox
does. The aggregator's result is held to a contract at least as strict as the service's: where the
service drops one offending metric and keeps the rest, this fails, so the entry is fixed before an
immutable criteria version points at it.

Each check prints one line. The run stops at the first failure and exits non-zero; on success each
metric is printed with its value, and those are the names the aggregation's `OutputMetrics` may
declare.
"""

import argparse
import ast
import hashlib
import json
import math
import numbers
import random
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

# The authored functions a traceback can be attributed to, in a frame line of its own.
CALLED = ("init", "update", "compute", "single_pass")
# A traceback frame line, which names the function that was running.
FRAME = re.compile(r'^  File ".*", line \d+, in (\w+)$')
# The functions the service calls, with the positional arguments it passes to each.
FUNCTIONS = (("init", 1), ("update", 3), ("compute", 2))
MAX_METRICS = 200
MIN_SAMPLES = 20
MISSING_MODULE = re.compile(r"ModuleNotFoundError: No module named '([^']+)'")
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
# Names the Hub's Identifier rule forbids, so a metric under one cannot be imported.
RESERVED = {
    "true",
    "false",
    "null",
    "in",
    "as",
    "break",
    "const",
    "continue",
    "else",
    "for",
    "function",
    "if",
    "import",
    "let",
    "loop",
    "package",
    "namespace",
    "return",
    "var",
    "void",
    "while",
}
# Names the service reports under the aggregation itself, next to its metrics.
SERVICE_NAMES = {"samples", "error"}
# The sandbox image carries these on top of the standard library, and installs nothing at run time.
SANDBOX_PACKAGES = {"numpy", "pandas", "scipy", "sklearn", "boto3", "botocore"}
# The sandbox runs CPython 3.12; its module list is read from the interpreter when that is what
# runs this script, and from this copy otherwise.
STDLIB_312_FALLBACK = frozenset(
    (
        "__future__",
        "_abc",
        "_aix_support",
        "_ast",
        "_asyncio",
        "_bisect",
        "_blake2",
        "_bz2",
        "_codecs",
        "_codecs_cn",
        "_codecs_hk",
        "_codecs_iso2022",
        "_codecs_jp",
        "_codecs_kr",
        "_codecs_tw",
        "_collections",
        "_collections_abc",
        "_compat_pickle",
        "_compression",
        "_contextvars",
        "_crypt",
        "_csv",
        "_ctypes",
        "_curses",
        "_curses_panel",
        "_datetime",
        "_dbm",
        "_decimal",
        "_elementtree",
        "_frozen_importlib",
        "_frozen_importlib_external",
        "_functools",
        "_gdbm",
        "_hashlib",
        "_heapq",
        "_imp",
        "_io",
        "_json",
        "_locale",
        "_lsprof",
        "_lzma",
        "_markupbase",
        "_md5",
        "_msi",
        "_multibytecodec",
        "_multiprocessing",
        "_opcode",
        "_operator",
        "_osx_support",
        "_overlapped",
        "_pickle",
        "_posixshmem",
        "_posixsubprocess",
        "_py_abc",
        "_pydatetime",
        "_pydecimal",
        "_pyio",
        "_pylong",
        "_queue",
        "_random",
        "_scproxy",
        "_sha1",
        "_sha2",
        "_sha3",
        "_signal",
        "_sitebuiltins",
        "_socket",
        "_sqlite3",
        "_sre",
        "_ssl",
        "_stat",
        "_statistics",
        "_string",
        "_strptime",
        "_struct",
        "_symtable",
        "_thread",
        "_threading_local",
        "_tkinter",
        "_tokenize",
        "_tracemalloc",
        "_typing",
        "_uuid",
        "_warnings",
        "_weakref",
        "_weakrefset",
        "_winapi",
        "_wmi",
        "_zoneinfo",
        "abc",
        "aifc",
        "antigravity",
        "argparse",
        "array",
        "ast",
        "asyncio",
        "atexit",
        "audioop",
        "base64",
        "bdb",
        "binascii",
        "bisect",
        "builtins",
        "bz2",
        "cProfile",
        "calendar",
        "cgi",
        "cgitb",
        "chunk",
        "cmath",
        "cmd",
        "code",
        "codecs",
        "codeop",
        "collections",
        "colorsys",
        "compileall",
        "concurrent",
        "configparser",
        "contextlib",
        "contextvars",
        "copy",
        "copyreg",
        "crypt",
        "csv",
        "ctypes",
        "curses",
        "dataclasses",
        "datetime",
        "dbm",
        "decimal",
        "difflib",
        "dis",
        "doctest",
        "email",
        "encodings",
        "ensurepip",
        "enum",
        "errno",
        "faulthandler",
        "fcntl",
        "filecmp",
        "fileinput",
        "fnmatch",
        "fractions",
        "ftplib",
        "functools",
        "gc",
        "genericpath",
        "getopt",
        "getpass",
        "gettext",
        "glob",
        "graphlib",
        "grp",
        "gzip",
        "hashlib",
        "heapq",
        "hmac",
        "html",
        "http",
        "idlelib",
        "imaplib",
        "imghdr",
        "importlib",
        "inspect",
        "io",
        "ipaddress",
        "itertools",
        "json",
        "keyword",
        "lib2to3",
        "linecache",
        "locale",
        "logging",
        "lzma",
        "mailbox",
        "mailcap",
        "marshal",
        "math",
        "mimetypes",
        "mmap",
        "modulefinder",
        "msilib",
        "msvcrt",
        "multiprocessing",
        "netrc",
        "nis",
        "nntplib",
        "nt",
        "ntpath",
        "nturl2path",
        "numbers",
        "opcode",
        "operator",
        "optparse",
        "os",
        "ossaudiodev",
        "pathlib",
        "pdb",
        "pickle",
        "pickletools",
        "pipes",
        "pkgutil",
        "platform",
        "plistlib",
        "poplib",
        "posix",
        "posixpath",
        "pprint",
        "profile",
        "pstats",
        "pty",
        "pwd",
        "py_compile",
        "pyclbr",
        "pydoc",
        "pydoc_data",
        "pyexpat",
        "queue",
        "quopri",
        "random",
        "re",
        "readline",
        "reprlib",
        "resource",
        "rlcompleter",
        "runpy",
        "sched",
        "secrets",
        "select",
        "selectors",
        "shelve",
        "shlex",
        "shutil",
        "signal",
        "site",
        "smtplib",
        "sndhdr",
        "socket",
        "socketserver",
        "spwd",
        "sqlite3",
        "sre_compile",
        "sre_constants",
        "sre_parse",
        "ssl",
        "stat",
        "statistics",
        "string",
        "stringprep",
        "struct",
        "subprocess",
        "sunau",
        "symtable",
        "sys",
        "sysconfig",
        "syslog",
        "tabnanny",
        "tarfile",
        "telnetlib",
        "tempfile",
        "termios",
        "textwrap",
        "this",
        "threading",
        "time",
        "timeit",
        "tkinter",
        "token",
        "tokenize",
        "tomllib",
        "trace",
        "traceback",
        "tracemalloc",
        "tty",
        "turtle",
        "turtledemo",
        "types",
        "typing",
        "unicodedata",
        "unittest",
        "urllib",
        "uu",
        "uuid",
        "venv",
        "warnings",
        "wave",
        "weakref",
        "webbrowser",
        "winreg",
        "winsound",
        "wsgiref",
        "xdrlib",
        "xml",
        "xmlrpc",
        "zipapp",
        "zipfile",
        "zipimport",
        "zlib",
        "zoneinfo",
    )
)
PYTHON_312_STDLIB = (
    frozenset(sys.stdlib_module_names) if sys.version_info[:2] == (3, 12) else STDLIB_312_FALLBACK
)
TIMEOUT = 120
TOLERANCE = 1e-9
UNEVEN_CANDIDATES = (3, 4, 5, 7, 11, 13)


class CheckFailed(Exception):
    """A failed check, carrying what to fix."""


def report(check, detail=""):
    print(f"PASS - {check}{': ' + detail if detail else ''}")


def parsed(path):
    """The file at `path` as a syntax tree, or a failure naming where it does not parse."""
    try:
        return ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        raise CheckFailed(
            f"{Path(path).name} is not valid Python: line {exc.lineno}: {exc.msg}"
        ) from exc


def defined(tree, name):
    """The `def name` the module defines at its top level, or None when it defines none."""
    return next(
        (node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name),
        None,
    )


def run(path, samples, *arguments):
    """What the file at `path` prints, run as its own process over `samples` on standard input.

    A process of its own per run is how the service runs the aggregator: once, over samples
    nothing else reads afterwards. An aggregator that keeps module-level state or mutates a sample
    therefore gets the same result here as it would there, instead of failing a check over a
    difference only the repeated runs below could produce.
    """
    records = "".join(json.dumps(sample) + "\n" for sample in samples).encode("utf-8")
    try:
        finished = subprocess.run(
            [sys.executable, "-I", str(path), *arguments],
            input=records,
            capture_output=True,
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        raise CheckFailed(
            f"{Path(path).name} did not finish within {TIMEOUT} seconds over "
            f"{len(samples)} samples; do less per sample"
        ) from exc
    if finished.returncode:
        raise CheckFailed(failure_of(path, finished.stderr.decode("utf-8", "replace")))
    printed = finished.stdout.decode("utf-8", "replace").strip()
    if not printed:
        raise CheckFailed(
            f"{Path(path).name} printed no result; the entry point it ends with "
            "writes the result to standard output"
        )
    try:
        return json.loads(printed)
    except ValueError as exc:
        raise CheckFailed(f"{Path(path).name} printed something other than JSON: {exc}") from exc


def failure_of(path, error):
    """What a non-zero exit says: what the file ended on, and which function was running."""
    lines = [line for line in error.splitlines() if line.strip()]
    missing = MISSING_MODULE.search(error)
    if missing and missing.group(1).split(".")[0] in SANDBOX_PACKAGES:
        return (
            f"{missing.group(1).split('.')[0]} is available in the sandbox but is not installed on "
            "this machine, so the aggregator cannot be checked here. Do not install it without the "
            "user: ask them to install it in their own environment, or to rewrite the aggregator "
            "with the standard library"
        )
    if not lines:
        return f"{Path(path).name} exited non-zero without a message"
    if "Traceback (most recent call last):" not in error:
        return f"{Path(path).name}: {lines[-1]}"  # it stopped on a message of its own
    if "is not JSON serializable" in lines[-1]:
        return (
            f"{Path(path).name} returned a value that is not a plain number ({lines[-1]}); "
            "return each value as float(...)"
        )
    running = [name for line in lines for name in FRAME.findall(line) if name in CALLED]
    where = f"while running {running[0]}" if running else "while being imported"
    return f"{Path(path).name} raised {where}: {lines[-1]}"


def read_samples(path):
    samples = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError as exc:
                raise CheckFailed(f"{path} line {number} is not JSON: {exc}") from exc
            if not isinstance(record, dict):
                raise CheckFailed(
                    f"{path} line {number} is not an object; one sample record per line"
                )
            samples.append(record)
    if len(samples) < MIN_SAMPLES:
        raise CheckFailed(
            f"{path} holds {len(samples)} samples; write at least {MIN_SAMPLES}, covering every "
            "class and some wrong predictions, so the comparison means something"
        )
    return samples


def check_imports(tree):
    """Every module the aggregator imports is one the sandbox has."""
    available = PYTHON_312_STDLIB | SANDBOX_PACKAGES
    unavailable, relative = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            unavailable += [
                alias.name for alias in node.names if alias.name.split(".")[0] not in available
            ]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                relative.append("." * node.level + (node.module or ""))
            elif node.module and node.module.split(".")[0] not in available:
                unavailable.append(node.module)
    if relative:
        raise CheckFailed(
            f"{', '.join(sorted(set(relative)))} is a relative import, and the "
            "aggregator runs on its own, by path, with no package around it"
        )
    if unavailable:
        raise CheckFailed(
            f"{', '.join(sorted(set(unavailable)))} is not available in the sandbox, which runs "
            "Python 3.12 and installs nothing at run time. Use the standard library of that "
            "version or " + ", ".join(sorted(SANDBOX_PACKAGES))
        )
    report("imports", "every import is available in the sandbox")


def check_functions(tree):
    """`init`, `update` and `compute` are defined, take the arguments the service passes, and the
    entry point this smoke test runs is still there."""
    for name, count in FUNCTIONS:
        function = defined(tree, name)
        if function is None:
            raise CheckFailed(
                f"the module defines no callable {name}; it needs init(context), "
                "update(state, batch, context) and compute(state, context)"
            )
        refused = refusal(function, count)
        if refused:
            raise CheckFailed(
                f"{name} cannot be called with {count} positional argument(s): {refused}"
            )
    if not runs_as_main(tree):
        raise CheckFailed(
            'the module has no `if __name__ == "__main__":` block; keep the entry '
            "point the template ends with, which is how this smoke test runs the "
            "aggregator"
        )
    report("functions", "init(context), update(state, batch, context), compute(state, context)")


def refusal(function, count):
    """Why `function` cannot be called with `count` positional arguments, or None when it can."""
    positional = function.args.posonlyargs + function.args.args
    required = len(positional) - len(function.args.defaults)
    keyword_only = [
        argument.arg
        for argument, default in zip(function.args.kwonlyargs, function.args.kw_defaults)
        if default is None
    ]
    if keyword_only:
        return f"it requires {', '.join(keyword_only)} as a keyword argument"
    if count < required:
        return f"it takes {required} positional argument(s)"
    if count > len(positional) and function.args.vararg is None:
        return f"it takes {len(positional)} positional argument(s)"
    return None


def runs_as_main(tree):
    """Whether the module keeps the `if __name__ == "__main__":` block that runs it."""
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        parts = list(ast.walk(node.test))
        if any(isinstance(part, ast.Name) and part.id == "__name__" for part in parts) and any(
            isinstance(part, ast.Constant) and part.value == "__main__" for part in parts
        ):
            return True
    return False


def metrics_of(result):
    """The result as {name: value}, held to the contract above."""
    if not isinstance(result, (list, tuple)):
        raise CheckFailed(
            f"compute returned a {type(result).__name__}; it must return a list of "
            '{"name": <identifier>, "value": <finite number>}'
        )
    if not result:
        raise CheckFailed("compute returned no metric; it must return at least one")
    if len(result) > MAX_METRICS:
        raise CheckFailed(f"compute returned {len(result)} metrics; at most {MAX_METRICS} are kept")
    metrics = {}
    for entry in result:
        if not isinstance(entry, dict) or "name" not in entry or "value" not in entry:
            raise CheckFailed(f'{entry!r} is not a {{"name", "value"}} object')
        name, value = entry.get("name"), entry.get("value")
        if not isinstance(name, str) or not NAME.match(name):
            raise CheckFailed(
                f"{name!r} is not a metric name: letters, digits and underscores, not "
                "starting with a digit, at most 64 characters"
            )
        if name in RESERVED:
            raise CheckFailed(
                f"{name} is a reserved word an expression cannot reference, so the "
                "criteria would be rejected on import; rename the metric"
            )
        if name in SERVICE_NAMES:
            raise CheckFailed(
                f"{name} is a name the service reports under the aggregation itself, so "
                "the metric would be overwritten or read as a failure; rename it"
            )
        if name in metrics:
            raise CheckFailed(f"{name} is returned twice; every metric name is returned once")
        metrics[name] = number_of(name, value)
    return metrics


def number_of(name, value):
    """`value` as a float, or a failure naming what is wrong with it."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise CheckFailed(
            f"{name} has the value {value!r}; every value is a finite real number, "
            "so report an undefined ratio as 0.0"
        )
    try:
        number = float(value)
    except OverflowError as exc:
        raise CheckFailed(f"{name} is too large to report as a number: {exc}") from exc
    if not math.isfinite(number):
        raise CheckFailed(
            f"{name} has the value {value!r}; every value is a finite real number, "
            "so report an undefined ratio as 0.0"
        )
    return number


def compare(what, left_label, left, right_label, right):
    """Fail when the two results differ in their names or in any value, naming each side."""
    only_left = sorted(set(left) - set(right))
    only_right = sorted(set(right) - set(left))
    if only_left or only_right:
        sides = [
            f"only in {label}: {', '.join(names)}"
            for label, names in ((left_label, only_left), (right_label, only_right))
            if names
        ]
        raise CheckFailed(f"{what}: " + "; ".join(sides))
    differing = [
        f"{name}: {left_label} {left[name]!r}, {right_label} {right[name]!r}"
        for name in sorted(left)
        if abs(left[name] - right[name]) > TOLERANCE
    ]
    if differing:
        raise CheckFailed(f"{what}: " + "; ".join(differing))


def uneven_size(count):
    """A batch size that splits `count` samples unevenly."""
    for size in UNEVEN_CANDIDATES:
        if count % size:
            return size
    return count - 1


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate(aggregator, samples_path, single_pass_path, expect_metrics):
    samples = read_samples(samples_path)
    report("samples", f"{len(samples)} records read from {samples_path}")

    tree = parsed(aggregator)
    check_imports(tree)
    check_functions(tree)

    whole = metrics_of(run(aggregator, samples, str(len(samples))))
    report("metrics", f"{len(whole)} metrics, each a finite number under a unique name")

    uneven = uneven_size(len(samples))
    for size in (1, uneven):
        compare(
            f"batches of {size} give a different result, so the metrics depend on where a batch "
            "ends; accumulate in update and derive the metrics in compute",
            f"one batch of {len(samples)}",
            whole,
            f"batches of {size}",
            metrics_of(run(aggregator, samples, str(size))),
        )
    report("batching", f"batches of {len(samples)}, 1 and {uneven} agree")

    shuffled = random.Random(0).sample(samples, len(samples))
    compare(
        "another order gives a different result, and the service delivers the samples in the "
        "order they finish, which varies between runs",
        "the file's order",
        whole,
        "a shuffled order",
        metrics_of(run(aggregator, shuffled, str(uneven))),
    )
    report("order", "a shuffled order gives the same result")

    if defined(parsed(single_pass_path), "single_pass") is None:
        raise CheckFailed(f"{Path(single_pass_path).name} defines no callable single_pass(samples)")
    checked = run(single_pass_path, samples)
    if not isinstance(checked, dict):
        raise CheckFailed(
            f"single_pass returned a {type(checked).__name__}; it must return "
            "{name: value} for the same metrics as the aggregator"
        )
    checked = {name: number_of(f"single_pass {name}", value) for name, value in checked.items()}
    compare(
        "the aggregator and the single-pass check disagree, so one of them is wrong",
        "the single-pass check",
        checked,
        "the aggregator",
        whole,
    )
    report("single-pass", "the aggregator matches the single-pass check")

    if expect_metrics is not None:
        compare(
            "the metrics returned are not the ones expected",
            "--expect-metrics",
            dict.fromkeys(expect_metrics, 0.0),
            "the aggregator",
            dict.fromkeys(whole, 0.0),
        )
        report("expect-metrics", "the metrics returned are the ones expected")

    print(
        "metrics for OutputMetrics: "
        + ", ".join(f"{name}={whole[name]:g}" for name in sorted(whole))
    )
    print(f"aggregator sha256: {digest(aggregator)}")


def main():
    if sys.version_info < (3, 10):
        print("FAIL - validate_aggregator.py needs Python 3.10 or later")
        return 1
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--aggregator", required=True, help="path to the aggregator")
    parser.add_argument("--samples", required=True, help="path to the JSON Lines sample records")
    parser.add_argument("--single-pass", required=True, help="path to the single-pass check")
    parser.add_argument(
        "--expect-metrics",
        help="the complete set of metric names the aggregator "
        "must return, quoted and comma-separated",
    )
    arguments = parser.parse_args()
    expect_metrics = None
    if arguments.expect_metrics:
        expect_metrics = [
            name.strip() for name in arguments.expect_metrics.split(",") if name.strip()
        ]
    try:
        validate(arguments.aggregator, arguments.samples, arguments.single_pass, expect_metrics)
    except (CheckFailed, OSError) as failure:
        print(f"FAIL - {failure}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
