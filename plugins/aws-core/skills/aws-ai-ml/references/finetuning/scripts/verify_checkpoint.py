#!/usr/bin/env python3
"""Compare a trained checkpoint with its base model before the checkpoint is evaluated.

Both sides are Hugging Face model folders, local or under an ``s3://`` prefix: the base
model's weights folder and the trained model's merged checkpoint. Only small files are
read: the JSON header of every ``*.safetensors`` file (byte-range reads on S3; tensor
data is never downloaded), ``model.safetensors.index.json``, ``config.json``,
``generation_config.json``, the chat template (``chat_template.jinja``, else the
``chat_template`` of ``tokenizer_config.json``), and the base's tokenizer metadata
(``tokenizer_config.json``, ``special_tokens_map.json``, and the ``added_tokens`` list at
the head of ``tokenizer.json``, read with a byte-range read).

Checks:

* tensors: count, names, shapes, and dtypes from the safetensors headers;
* ``config.json``: ``eos_token_id``, ``architectures``, ``tie_word_embeddings``, and the
  attention implementation (``attn_implementation``, ``_attn_implementation``), at the
  top level and inside ``text_config``;
* ``generation_config.json``: the set of ``eos_token_id`` values;
* chat template: sha256 of the candidate's template against the evaluation template
  (``--eval-template``; default: the base folder's template).

Each difference is a finding of kind ``benign`` or ``structural``. Benign, because the
loaded model behaves the same:

* ``lm_head.weight`` added with the shape of the embedding matrix (an untied output
  head materialized from tied embeddings);
* ``k_proj``/``v_proj`` weights missing only in the layers the base config declares
  KV-shared (``num_kv_shared_layers``: the last layers reuse an earlier layer's keys and
  values and ignore their own);
* tensors missing only under the prefix of an auxiliary head that the base config
  declares with a count above 0 (``AUX_HEADS``: a multi-token-prediction head, which
  the engine loads only for speculative decoding);
* a floating-point dtype change (the engine casts to the configured dtype);
* an attention-implementation setting added or changed (the same model with another
  attention kernel). A value that requests flash attention, such as
  ``flash_attention_2``, loads where the flash-attention package is installed, so its
  finding says how a runtime without that package loads the same weights
  (``FLASH_NOTE``);
* ``config.json`` ``eos_token_id`` changed while ``generation_config.json`` keeps the
  base's stop set, which is what generation stops on;
* a stop set added where the base had none (no ``generation_config.json``, or one
  without ``eos_token_id``), and a ``config.json`` ``eos_token_id`` added where the base
  had none, when every id is one of the base's own stop tokens: the union of the base
  config's ``eos_token_id`` (top level and ``text_config``), the tokenizer's eos token,
  and the chat template's end-of-turn token (``tokenizer_config.json`` ``eot_token``, or
  a special token of the template whose name marks a turn end), each resolved to an id
  through the tokenizer's added tokens; the report records it as ``base_stop_union``;
* ``tie_word_embeddings`` turned off together with an added ``lm_head.weight``.

Every other difference is structural: a missing or added tensor, a changed shape, a
changed ``architectures``, a changed or missing generation stop set, a missing config,
or a chat template that differs from the evaluation template.

Verdict: ``structural`` when any finding is structural, else ``benign_known`` when any
finding is benign, else ``identical``. ``basis`` is ``checks``.

Usage:
    python3 verify_checkpoint.py --base <folder or s3://.../> \
        --candidate <folder or s3://.../checkpoints/hf_merged/> \
        [--eval-template chat_template.jinja] \
        [--region REGION] [--out report.json]

Report (printed, and written to ``--out`` when given)::

    {"schema_version": "1.1", "verdict": "identical" | "benign_known" | "structural",
     "basis": "checks",
     "base": {"path", "tensor_count", "files"}, "candidate": {...},
     "tensors": {"missing", "added", "shape_changed", "dtype_changed"},
     "config": {key: {"base", "candidate"}}, "generation_eos": {"base", "candidate"},
     "base_stop_union": {"ids", "sources": {source: [ids]}},
     "chat_template": {"eval_sha256", "candidate_sha256", "base_sha256", "match"},
     "findings": [{"check", "kind": "benign" | "structural", "detail"}]}

Exit codes: 0 identical or benign_known; 2 invalid input or a read failure; 3 structural.

S3 reads use boto3 directly, because they are byte-range reads, which the SageMaker
Python SDK's S3 helpers do not offer. The module is importable: ``compare(base,
candidate, eval_template=None)`` works on two ``Folder`` objects, and
``main(argv, s3_client=...)`` accepts any object with ``list_objects_v2`` and
``get_object``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple

SCHEMA_VERSION = "1.1"
EXIT_OK = 0
EXIT_INPUT = 2
EXIT_STRUCTURAL = 3
MAX_HEADER_BYTES = 100 * 1024 * 1024
MAX_SMALL_FILE_BYTES = 64 * 1024 * 1024
FLOAT_DTYPES = {"F16", "BF16", "F32", "F64"}
CONFIG_KEYS = (
    "eos_token_id",
    "architectures",
    "tie_word_embeddings",
    "attn_implementation",
    "_attn_implementation",
)
ATTN_KEYS = {"attn_implementation", "_attn_implementation"}
# A config.json that requests flash attention loads as is only where the flash-attention
# package is installed; elsewhere the same weights load with another attention kernel.
FLASH_NOTE = (
    "the same model; a runtime without the flash-attention package loads its "
    "weights with another attention kernel, which may need a copy of config.json "
    "without the setting"
)
_KV_RE = re.compile(r"(?:^|\.)layers\.(\d+)\.self_attn\.(?:k_proj|v_proj)\.(?:weight|bias)$")
# Auxiliary heads a merge may drop: (config key, tensor-name prefix). The key is read at
# the top level of config.json and inside text_config; a count above 0 declares the head.
AUX_HEADS = (
    ("mtp_num_hidden_layers", "mtp."),
    ("mtp_num_hidden_layers", "model.mtp."),
    ("num_nextn_predict_layers", "mtp."),
    ("num_nextn_predict_layers", "model.mtp."),
)
# Special-token names that end a chat turn (``<|im_end|>``, ``<turn|>``, ``<end_of_turn>``,
# ``<|eot_id|>``, ``<|end|>``); a template token matching one is its end-of-turn token.
_END_OF_TURN_RE = re.compile(r"eot|end_of_turn|im_end|turn_end|end_turn|^<\|end\|>$|^<turn\|>$")
TOKENIZER_HEAD_BYTES = 4 * 1024 * 1024


class InputError(Exception):
    """A contract violation in the inputs, or a file that cannot be read."""


class Folder:
    """One model folder, local or on S3: the few files the comparison reads."""

    def __init__(self, path: str, s3_client: Any = None):
        self.path = path
        self._s3 = s3_client
        self._small: Dict[str, Optional[bytes]] = {}
        if path.startswith("s3://"):
            bucket, _, prefix = path[5:].partition("/")
            if not bucket:
                raise InputError(f"not an S3 prefix: {path}")
            if prefix and not prefix.endswith("/"):
                prefix += "/"
            self._bucket, self._prefix = bucket, prefix
            self.files = self._list_s3()
        else:
            root = Path(path)
            if not root.is_dir():
                raise InputError(f"model folder not found: {path}")
            self._root = root
            self.files = sorted(p.name for p in root.iterdir() if p.is_file())

    @property
    def is_s3(self) -> bool:
        return self.path.startswith("s3://")

    def _list_s3(self) -> List[str]:
        names: List[str] = []
        token = None
        while True:
            kwargs = {"Bucket": self._bucket, "Prefix": self._prefix, "Delimiter": "/"}
            if token:
                kwargs["ContinuationToken"] = token
            try:
                page = self._s3.list_objects_v2(**kwargs)
            except Exception as exc:  # noqa: BLE001 - any SDK failure is reported the same way
                raise InputError(
                    f"could not list {self.path}: {type(exc).__name__}: {exc}"
                ) from exc
            for item in page.get("Contents", []):
                name = item["Key"][len(self._prefix) :]
                if name and "/" not in name:
                    names.append(name)
            if not page.get("IsTruncated"):
                return sorted(names)
            token = page.get("NextContinuationToken")

    def read_range(self, name: str, start: int, length: int) -> bytes:
        if length <= 0:
            return b""
        if self.is_s3:
            try:
                body = self._s3.get_object(
                    Bucket=self._bucket,
                    Key=self._prefix + name,
                    Range=f"bytes={start}-{start + length - 1}",
                )["Body"]
                return body.read()
            except Exception as exc:  # noqa: BLE001
                raise InputError(
                    f"could not read {self.path}{name}: " f"{type(exc).__name__}: {exc}"
                ) from exc
        with open(self._root / name, "rb") as handle:
            handle.seek(start)
            return handle.read(length)

    def read_small(self, name: str) -> Optional[bytes]:
        """A whole small file, or ``None`` when the folder has no such file (read once)."""
        if name not in self._small:
            self._small[name] = self._read_small(name)
        return self._small[name]

    def _read_small(self, name: str) -> Optional[bytes]:
        if name not in self.files:
            return None
        if self.is_s3:
            try:
                obj = self._s3.get_object(Bucket=self._bucket, Key=self._prefix + name)
                if obj.get("ContentLength", 0) > MAX_SMALL_FILE_BYTES:
                    raise InputError(f"{self.path}{name} is too large to read as metadata")
                return obj["Body"].read()
            except InputError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise InputError(
                    f"could not read {self.path}{name}: " f"{type(exc).__name__}: {exc}"
                ) from exc
        path = self._root / name
        if path.stat().st_size > MAX_SMALL_FILE_BYTES:
            raise InputError(f"{path} is too large to read as metadata")
        return path.read_bytes()

    def read_json(self, name: str) -> Optional[Any]:
        raw = self.read_small(name)
        if raw is None:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise InputError(f"{self.path}: {name} is not valid JSON: {exc}") from exc


def safetensors_header(folder: Folder, name: str) -> Dict[str, Dict[str, Any]]:
    """Tensor name -> {dtype, shape} from one safetensors file's JSON header."""
    head = folder.read_range(name, 0, 8)
    if len(head) != 8:
        raise InputError(f"{folder.path}: {name} is shorter than a safetensors header")
    (size,) = struct.unpack("<Q", head)
    if size <= 0 or size > MAX_HEADER_BYTES:
        raise InputError(f"{folder.path}: {name} declares an implausible header size {size}")
    raw = folder.read_range(name, 8, size)
    try:
        header = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise InputError(f"{folder.path}: {name} has an unreadable header: {exc}") from exc
    if not isinstance(header, dict):
        raise InputError(f"{folder.path}: {name} header is not a JSON object")
    out: Dict[str, Dict[str, Any]] = {}
    for tensor, info in header.items():
        if tensor == "__metadata__" or not isinstance(info, dict):
            continue
        out[tensor] = {"dtype": info.get("dtype"), "shape": list(info.get("shape") or [])}
    return out


def tensor_layout(folder: Folder) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """Every tensor of the folder and the safetensors files it was read from."""
    index = folder.read_json("model.safetensors.index.json")
    if isinstance(index, dict) and isinstance(index.get("weight_map"), dict):
        shards = sorted(set(index["weight_map"].values()))
    else:
        shards = [f for f in folder.files if f.endswith(".safetensors")]
    if not shards:
        raise InputError(f"{folder.path}: no safetensors files")
    missing = [s for s in shards if s not in folder.files]
    if missing:
        raise InputError(f"{folder.path}: the index names missing shards {missing}")
    tensors: Dict[str, Dict[str, Any]] = {}
    for shard in shards:
        tensors.update(safetensors_header(folder, shard))
    return tensors, shards


def chat_template(folder: Folder) -> Optional[str]:
    raw = folder.read_small("chat_template.jinja")
    if raw is not None:
        return raw.decode("utf-8")
    tok = folder.read_json("tokenizer_config.json")
    template = tok.get("chat_template") if isinstance(tok, dict) else None
    if isinstance(template, list):
        named = {t.get("name"): t.get("template") for t in template if isinstance(t, dict)}
        template = named.get("default")
    return template if isinstance(template, str) else None


def sha256_text(text: Optional[str]) -> Optional[str]:
    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


def config_view(cfg: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The checked keys, top level and inside ``text_config``, as dotted names."""
    out: Dict[str, Any] = {}
    if not isinstance(cfg, Mapping):
        return out
    for scope, block in (("", cfg), ("text_config.", cfg.get("text_config"))):
        if not isinstance(block, Mapping):
            continue
        for key in CONFIG_KEYS:
            if key in block:
                out[scope + key] = block[key]
    return out


def _config_int(cfg: Optional[Mapping[str, Any]], key: str) -> Optional[int]:
    if not isinstance(cfg, Mapping):
        return None
    for block in (cfg.get("text_config"), cfg):
        if isinstance(block, Mapping) and isinstance(block.get(key), int):
            return block[key]
    return None


def _eos_set(value: Any) -> Optional[Set[int]]:
    if value is None:
        return None
    values = value if isinstance(value, list) else [value]
    return {v for v in values if isinstance(v, int)}


def _kv_shared_layers(cfg: Optional[Mapping[str, Any]]) -> Set[int]:
    shared = _config_int(cfg, "num_kv_shared_layers")
    layers = _config_int(cfg, "num_hidden_layers")
    if not shared or not layers or shared > layers:
        return set()
    return set(range(layers - shared, layers))


def _aux_heads(cfg: Optional[Mapping[str, Any]]) -> List[Tuple[str, int, str]]:
    """(dotted config key, count, tensor prefix) for each ``AUX_HEADS`` entry declared above 0."""
    out: List[Tuple[str, int, str]] = []
    if not isinstance(cfg, Mapping):
        return out
    for key, prefix in AUX_HEADS:
        for scope, block in (("", cfg), ("text_config.", cfg.get("text_config"))):
            value = block.get(key) if isinstance(block, Mapping) else None
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                out.append((scope + key, value, prefix))
                break
    return out


def _token_content(value: Any) -> Optional[str]:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping) and isinstance(value.get("content"), str):
        return value["content"]
    return None


def _added_tokens_from_list(items: Any) -> Dict[str, Tuple[int, bool]]:
    out: Dict[str, Tuple[int, bool]] = {}
    for item in items if isinstance(items, list) else []:
        if (
            isinstance(item, Mapping)
            and isinstance(item.get("id"), int)
            and isinstance(item.get("content"), str)
        ):
            out[item["content"]] = (item["id"], bool(item.get("special", False)))
    return out


def tokenizer_added_tokens(folder: Folder) -> Dict[str, Tuple[int, bool]]:
    """Added-token content -> (id, special): ``tokenizer_config.json``'s
    ``added_tokens_decoder``, else the ``added_tokens`` list of ``tokenizer.json``; none from a
    ``tokenizer.json`` too large or unreadable, which leaves the stop union smaller."""
    tok = folder.read_json("tokenizer_config.json")
    decoder = tok.get("added_tokens_decoder") if isinstance(tok, Mapping) else None
    out: Dict[str, Tuple[int, bool]] = {}
    if isinstance(decoder, Mapping):
        for key, info in decoder.items():
            content = _token_content(info)
            if content is not None and str(key).isdigit():
                special = info.get("special", True) if isinstance(info, Mapping) else True
                out[content] = (int(key), bool(special))
    if out or "tokenizer.json" not in folder.files:
        return out
    # added_tokens sits at the head of tokenizer.json; read only that window when it holds
    # the whole list, else the whole file.
    head = folder.read_range("tokenizer.json", 0, TOKENIZER_HEAD_BYTES).decode("utf-8", "ignore")
    at = head.find('"added_tokens"')
    start = head.find("[", at) if at >= 0 else -1
    if start >= 0:
        try:
            items, _ = json.JSONDecoder().raw_decode(head, start)
            return _added_tokens_from_list(items)
        except ValueError:
            pass
    try:
        full = json.loads((folder.read_small("tokenizer.json") or b"{}").decode("utf-8"))
    except (ValueError, InputError):
        return out
    return _added_tokens_from_list(full.get("added_tokens") if isinstance(full, Mapping) else None)


def _tokenizer_eos(folder: Folder) -> Optional[str]:
    for name in ("tokenizer_config.json", "special_tokens_map.json"):
        data = folder.read_json(name)
        content = _token_content(data.get("eos_token")) if isinstance(data, Mapping) else None
        if content:
            return content
    return None


def _end_of_turn_tokens(
    folder: Folder, template: Optional[str], added: Mapping[str, Tuple[int, bool]]
) -> List[str]:
    """``tokenizer_config.json``'s ``eot_token``, and the template's special tokens whose
    name marks a turn end."""
    tok = folder.read_json("tokenizer_config.json")
    found: List[str] = []
    eot = _token_content(tok.get("eot_token")) if isinstance(tok, Mapping) else None
    if eot:
        found.append(eot)
    for content, (_, special) in sorted(added.items()):
        if (
            special
            and template
            and content in template
            and _END_OF_TURN_RE.search(content)
            and content not in found
        ):
            found.append(content)
    return found


def base_stop_union(
    folder: Folder,
    cfg: Optional[Mapping[str, Any]],
    gen: Optional[Mapping[str, Any]],
    template: Optional[str],
) -> Dict[str, Any]:
    """The base's own stop-token ids, per source: config eos (top level and
    ``text_config``), the generation stop set, the tokenizer's eos token, and the chat
    template's end-of-turn token."""
    sources: Dict[str, List[int]] = {}

    def add(name: str, ids: Iterable[int]) -> None:
        ids = sorted(set(ids))
        if ids:
            sources[name] = ids

    if isinstance(cfg, Mapping):
        add("config.eos_token_id", _eos_set(cfg.get("eos_token_id")) or ())
        text = cfg.get("text_config")
        if isinstance(text, Mapping):
            add("config.text_config.eos_token_id", _eos_set(text.get("eos_token_id")) or ())
    if isinstance(gen, Mapping):
        add("generation_config.eos_token_id", _eos_set(gen.get("eos_token_id")) or ())
    added = tokenizer_added_tokens(folder)
    eos = _tokenizer_eos(folder)
    if eos in added:
        add("tokenizer_eos", [added[eos][0]])
    add(
        "template_end_of_turn",
        [added[t][0] for t in _end_of_turn_tokens(folder, template, added) if t in added],
    )
    ids = sorted(set().union(*sources.values())) if sources else []
    return {"ids": ids, "sources": sources}


def _embedding_shape(tensors: Mapping[str, Mapping[str, Any]]) -> Optional[List[int]]:
    for name, info in tensors.items():
        if name.endswith("embed_tokens.weight"):
            return list(info["shape"])
    return None


def _finding(check: str, kind: str, detail: str) -> Dict[str, str]:
    return {"check": check, "kind": kind, "detail": detail}


def compare_tensors(
    base: Mapping[str, Mapping[str, Any]],
    cand: Mapping[str, Mapping[str, Any]],
    base_cfg: Optional[Mapping[str, Any]],
) -> Tuple[Dict[str, Any], List[dict]]:
    findings: List[dict] = []
    missing = sorted(set(base) - set(cand))
    added = sorted(set(cand) - set(base))
    shape_changed = [
        {"name": n, "base": base[n]["shape"], "candidate": cand[n]["shape"]}
        for n in sorted(set(base) & set(cand))
        if base[n]["shape"] != cand[n]["shape"]
    ]
    dtype_changed = [
        {"name": n, "base": base[n]["dtype"], "candidate": cand[n]["dtype"]}
        for n in sorted(set(base) & set(cand))
        if base[n]["dtype"] != cand[n]["dtype"]
    ]

    shared = _kv_shared_layers(base_cfg)
    kv_missing, other_missing = [], []
    for name in missing:
        match = _KV_RE.search(name)
        if match and int(match.group(1)) in shared:
            kv_missing.append(name)
        else:
            other_missing.append(name)
    if kv_missing:
        findings.append(
            _finding(
                "tensors",
                "benign",
                f"{len(kv_missing)} k_proj/v_proj tensors missing only in the "
                "KV-shared layers, which ignore their own keys and values",
            )
        )
    aux = _aux_heads(base_cfg)
    aux_missing: Dict[Tuple[str, int], List[str]] = {}
    unexplained: List[str] = []
    for name in other_missing:
        head = next(((key, count) for key, count, prefix in aux if name.startswith(prefix)), None)
        if head is None:
            unexplained.append(name)
        else:
            aux_missing.setdefault(head, []).append(name)
    for (key, count), names in sorted(aux_missing.items()):
        findings.append(
            _finding(
                "tensors",
                "benign",
                f"{len(names)} tensors missing under an auxiliary head declared "
                f"by {key}={count}; not loaded without speculative decoding",
            )
        )
    if unexplained:
        findings.append(
            _finding(
                "tensors",
                "structural",
                f"{len(unexplained)} base tensors missing, e.g. " f"{unexplained[:3]}",
            )
        )

    embed = _embedding_shape(base)
    head_added = [
        n
        for n in added
        if n.endswith("lm_head.weight") and embed is not None and list(cand[n]["shape"]) == embed
    ]
    other_added = [n for n in added if n not in head_added]
    if head_added:
        findings.append(
            _finding(
                "tensors",
                "benign",
                "lm_head.weight added with the embedding's shape (an untied " "output head)",
            )
        )
    if other_added:
        findings.append(
            _finding(
                "tensors", "structural", f"{len(other_added)} tensors added, e.g. {other_added[:3]}"
            )
        )
    if shape_changed:
        findings.append(
            _finding(
                "tensors",
                "structural",
                f"{len(shape_changed)} tensors changed shape, e.g. " f"{shape_changed[0]['name']}",
            )
        )
    float_only = all(
        d["base"] in FLOAT_DTYPES and d["candidate"] in FLOAT_DTYPES for d in dtype_changed
    )
    if dtype_changed:
        findings.append(
            _finding(
                "tensors",
                "benign" if float_only else "structural",
                f"{len(dtype_changed)} tensors changed dtype, e.g. "
                f"{dtype_changed[0]['base']} -> {dtype_changed[0]['candidate']}",
            )
        )
    summary = {
        "missing": missing,
        "added": added,
        "shape_changed": shape_changed,
        "dtype_changed": dtype_changed,
    }
    return summary, findings


def _inside(ids: Optional[Set[int]], union: Optional[Set[int]]) -> bool:
    """True for a non-empty id set made only of the base's own stop ids."""
    return bool(ids) and bool(union) and ids <= union  # type: ignore[operator]


def compare_configs(
    base_cfg: Optional[Mapping[str, Any]],
    cand_cfg: Optional[Mapping[str, Any]],
    base_gen: Optional[Mapping[str, Any]],
    cand_gen: Optional[Mapping[str, Any]],
    head_added: bool,
    base_union: Optional[Set[int]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], List[dict]]:
    findings: List[dict] = []
    if base_cfg is None or cand_cfg is None:
        side = "base" if base_cfg is None else "candidate"
        findings.append(_finding("config", "structural", f"the {side} has no config.json"))
    base_view, cand_view = config_view(base_cfg), config_view(cand_cfg)
    diffs = {
        k: {"base": base_view.get(k), "candidate": cand_view.get(k)}
        for k in sorted(set(base_view) | set(cand_view))
        if base_view.get(k) != cand_view.get(k)
    }

    base_stop = _eos_set((base_gen or {}).get("eos_token_id"))
    cand_stop = _eos_set((cand_gen or {}).get("eos_token_id"))
    gen_eos = {
        "base": sorted(base_stop) if base_stop is not None else None,
        "candidate": sorted(cand_stop) if cand_stop is not None else None,
    }
    stop_kept = base_stop is not None and base_stop == cand_stop
    if base_stop != cand_stop:
        if base_stop is None and _inside(cand_stop, base_union):
            findings.append(
                _finding(
                    "generation_config",
                    "benign",
                    f"stop set added where the base had none: "
                    f"{gen_eos['candidate']}; ids are the base's own "
                    "eos/end-of-turn tokens",
                )
            )
        else:
            findings.append(
                _finding(
                    "generation_config",
                    "structural",
                    f"generation stop set changed: {gen_eos['base']} -> " f"{gen_eos['candidate']}",
                )
            )

    for key, pair in diffs.items():
        leaf = key.split(".")[-1]
        if leaf in ATTN_KEYS:
            flash = isinstance(pair["candidate"], str) and "flash" in pair["candidate"]
            note = FLASH_NOTE if flash else "the same model with another attention kernel"
            findings.append(
                _finding(
                    "config", "benign", f"{key} {pair['base']!r} -> {pair['candidate']!r}; {note}"
                )
            )
        elif leaf == "eos_token_id":
            added_own = pair["base"] is None and _inside(_eos_set(pair["candidate"]), base_union)
            kind = "benign" if stop_kept or added_own else "structural"
            note = (
                "generation_config.json keeps the base's stop set"
                if stop_kept
                else (
                    "ids are the base's own eos/end-of-turn tokens"
                    if added_own
                    else "and generation_config.json does not keep the base's stop set"
                )
            )
            findings.append(
                _finding("config", kind, f"{key} {pair['base']!r} -> {pair['candidate']!r}; {note}")
            )
        elif leaf == "tie_word_embeddings":
            untied = pair["candidate"] is False and head_added
            findings.append(
                _finding(
                    "config",
                    "benign" if untied else "structural",
                    f"{key} {pair['base']!r} -> {pair['candidate']!r}"
                    + ("; the untied head is present" if untied else ""),
                )
            )
        else:
            findings.append(
                _finding("config", "structural", f"{key} {pair['base']!r} -> {pair['candidate']!r}")
            )
    return diffs, gen_eos, findings


def _verdict(findings: List[dict]) -> str:
    kinds = {f["kind"] for f in findings}
    return (
        "structural"
        if "structural" in kinds
        else ("benign_known" if "benign" in kinds else "identical")
    )


def compare(base: Folder, candidate: Folder, eval_template: Optional[str] = None) -> Dict[str, Any]:
    """The comparison report for a base folder and a candidate folder."""
    base_tensors, base_files = tensor_layout(base)
    cand_tensors, cand_files = tensor_layout(candidate)
    base_cfg, cand_cfg = base.read_json("config.json"), candidate.read_json("config.json")
    base_gen = base.read_json("generation_config.json")
    cand_gen = candidate.read_json("generation_config.json")
    base_template = chat_template(base)
    union = base_stop_union(
        base, base_cfg, base_gen, eval_template if eval_template is not None else base_template
    )

    tensors, findings = compare_tensors(base_tensors, cand_tensors, base_cfg)
    embed = _embedding_shape(base_tensors)
    head_added = any(
        n.endswith("lm_head.weight")
        and embed is not None
        and list(cand_tensors[n]["shape"]) == embed
        for n in tensors["added"]
    )
    config_diffs, gen_eos, config_findings = compare_configs(
        base_cfg, cand_cfg, base_gen, cand_gen, head_added, set(union["ids"])
    )
    findings += config_findings

    base_sha = sha256_text(base_template)
    cand_sha = sha256_text(chat_template(candidate))
    eval_sha = sha256_text(eval_template) if eval_template is not None else base_sha
    match = cand_sha == eval_sha
    if not match:
        findings.append(
            _finding(
                "chat_template",
                "structural",
                (
                    "the candidate's chat template differs from the evaluation " "template"
                    if cand_sha
                    else "the candidate has no chat template"
                ),
            )
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "verdict": _verdict(findings),
        "basis": "checks",
        "base": {"path": base.path, "tensor_count": len(base_tensors), "files": base_files},
        "candidate": {
            "path": candidate.path,
            "tensor_count": len(cand_tensors),
            "files": cand_files,
        },
        "tensors": tensors,
        "config": config_diffs,
        "generation_eos": gen_eos,
        "base_stop_union": union,
        "chat_template": {
            "eval_sha256": eval_sha,
            "candidate_sha256": cand_sha,
            "base_sha256": base_sha,
            "match": match,
        },
        "findings": findings,
    }


def make_s3_client(region: Optional[str] = None):
    """An S3 client (boto3 is imported only here)."""
    os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")
    import boto3  # noqa: PLC0415 - optional dependency, needed only for S3 folders

    return boto3.client("s3", region_name=region) if region else boto3.client("s3")


def _parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare a trained checkpoint's tensor layout, config, and chat "
        "template with its base model."
    )
    parser.add_argument("--base", required=True, help="Base model folder (local or s3://).")
    parser.add_argument(
        "--candidate",
        required=True,
        help="Trained checkpoint folder (local or s3://), e.g. the model "
        "package's checkpoints/hf_merged/.",
    )
    parser.add_argument(
        "--eval-template",
        default=None,
        help="Chat template file the evaluation renders with (default: the "
        "base folder's template).",
    )
    parser.add_argument("--region", default=None, help="AWS region of the S3 buckets.")
    parser.add_argument("--out", default=None, help="Write the JSON report to this path.")
    return parser.parse_args(argv)


def _needs_s3(paths: Iterable[str]) -> bool:
    return any(p.startswith("s3://") for p in paths)


def main(argv: Optional[List[str]] = None, s3_client: Any = None) -> int:
    args = _parse_args(argv)
    try:
        client = s3_client
        if client is None and _needs_s3((args.base, args.candidate)):
            client = make_s3_client(args.region)
        eval_template = None
        if args.eval_template:
            path = Path(args.eval_template)
            if not path.is_file():
                raise InputError(f"evaluation template not found: {args.eval_template}")
            eval_template = path.read_text(encoding="utf-8")
        report = compare(Folder(args.base, client), Folder(args.candidate, client), eval_template)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT

    text = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(
            f"wrote {out}: verdict {report['verdict']} (basis {report['basis']}), "
            f"{len(report['findings'])} findings"
        )
    else:
        print(text)
    for finding in report["findings"]:
        print(f"{finding['kind']}: {finding['check']}: {finding['detail']}", file=sys.stderr)
    return EXIT_STRUCTURAL if report["verdict"] == "structural" else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
