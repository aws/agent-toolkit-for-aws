# Execution Environment

Synthetic dataset generation turns a spec into Python code and then runs that
code to produce the dataset. The generated code can only import a fixed set
of modules. A spec that asks for behavior requiring a module outside this
set cannot be implemented as written.

Read this before authoring a spec, and cross-check that the operations the
spec calls for can be expressed using only what's listed below.

## Allowed Modules

**Pre-imported standard library** — available in generated code without an
`import` statement:

```
abc, base64, collections, copy, csv, dataclasses, datetime, decimal, enum,
functools, glob, hashlib, io, itertools, json, logging, math, operator,
random, re, statistics, string, struct, textwrap, threading, time, typing,
uuid
```

**Optional third-party packages** — installed in the container, but generated
code must use an explicit `import` statement to bring them in:

```
faker, numpy, pandas
```

**Allowed stdlib submodules** — reachable by attribute or explicit import:

```
collections.abc
```

Any module not listed above is unavailable at run time, with one exception:
`os` also imports in the service, although the list omits it. A spec that
requires another module cannot be implemented as written. `pyarrow` is
refused, but `pandas.read_parquet` reads a parquet file.

## Consequences for Spec Authoring

These follow directly from the module set. Keep them in mind when writing
the spec's Input Data Preparation, Data Generation, and Data Verification
sections.

- **Retrieval is lexical.** No embedding, vector-store, or ANN library is on
  the allowlist. Semantic search, reranking, and dense retrieval cannot be
  specified — index via `re`, `pandas`, `hashlib`, or token counts instead.
  If a spec needs "look up the most relevant chunk", express it as a lexical
  operation (BM25 / TF-IDF / substring match), not as embedding similarity.

- **No external calls.** `subprocess` and every HTTP client are absent.
  Generated code cannot shell out to a converter, download a helper package,
  fetch a parser, or call an external API. Any preprocessing that needs those
  must happen *before* the data is uploaded, not as part of the spec.

- **Multi-file corpora work.** `glob` is present, so a spec's Input Data
  Preparation can walk a directory of input files (see *Input Data Arrives as
  a Path*).

## Input Data Arrives as a Path

`prepare_batch(batch_size, generator_llm, input_data)` receives the job's
input data as a local path string, not as loaded records. The spec's Input
Data Preparation says how to open and parse it, for example reading a JSONL
file line by line.

`input_data` is the path of one staged file that the service picks, never
the directory. The service stages every input file under one directory,
keeps the S3 sub-prefixes of `InputDataS3Uri` as subdirectories, and puts
the job's own `generation.py` and `verifiers.py` in the same directory. So
when the job's input is a folder of several files, name every file in the
spec and have the code find each one by name or extension in the directory
that holds `input_data` (a recursive `glob` sees the subdirectories); do
not rely on which file the path names, and skip the two code files.

In a `CodeArtifacts` job the listed input types arrive byte for byte (a
`.sqlite` or `.db` file as the raw database file), except PDF and DOCX
files: each arrives as its extracted UTF-8 text under the same name, and
one with fewer than 100 extractable characters fails the whole job
(`PdfExtractionError` or `DocxExtractionError`).

## Restricted Builtins

The generated code runs under RestrictedPython, which rejects `eval`,
`exec`, and `compile`. A spec must not ask for a value to be computed by
evaluating an expression string, such as a formula; state the computation
as explicit arithmetic over parsed numbers.

RestrictedPython also rejects `nonlocal` statements, so a nested function
cannot assign to a variable of the function around it.
