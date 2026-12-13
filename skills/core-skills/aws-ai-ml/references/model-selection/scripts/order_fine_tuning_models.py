"""Order the fine-tunable model list of Step 3A on the benchmark that measures the use case.

Usage:
    python3 order_fine_tuning_models.py --models-file "${TMPDIR:-/tmp}/model-selection-fine-tunable.json"
        --use-case <key> [--output-file PATH]

Input. `--models-file` is the list `get_model_names.py <hub-name> --with-license` printed: one
object per model, `{"name", "model_name", "license", "source_url", "model_access"}`, in the script's
alphabetical order. The list is the whole set of fine-tunable models. This script drops none,
adds none, and runs no catalog or Search call.

Use case. `--use-case` is a key of references/use-case-benchmarks.md (`none` included). The boards
are that row's boards, in its order. No board measures the `none` use cases, so their row names
the general-knowledge board, which stands in for one. Each board joins references/benchmarks/<board>.md
to model-ids.md through the exact hub id. A board covers the list when at least
rank_by_proximity.MIN_SCORED models have a score, and the first board that covers orders it (the
coverage rule of rank_by_proximity).

Order. With a covering board, the scored models come first by score, high to low, ties by
case-folded hub id, and the unscored models follow in the alphabetical order of the input. With
no covering board, the input order stays. Each model gets a `selection_basis`, the words the
reply gives for its place: `highest <kind> score in this list`, `next-highest <kind> score in this
list`, or `no <kind> score (quality unknown, not low)`, where <kind> is the plain words of the
board (rank_by_proximity.BOARD_WORDS). With no covering board every basis is `alphabetical order
(no benchmark orders this list)`. Scores never leave this script: the output holds no score, no
benchmark name, and no source link.

Output. JSON with `use_case`, `order` (`benchmark` or `alphabetical`), `fallback` (true for the
`none` use case, whose board is the general-knowledge one), `scored` (the models with a score on
the ordering board), `count`, `guidance` (the sentences the reply gives about the order), and
`models`, every input model once in the output order with its input fields and `selection_basis`.
`--output-file` writes the same JSON to a file, and stdout always carries it whole.

Exit 1 with one `Error:` line on stderr for an unreadable or malformed models file, an unknown
use-case key, or a malformed bundled table.
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rank_by_proximity import BOARD_WORDS, REFERENCES_PATH, coverage, write_cut_file  # noqa: E402
from shortlist_tables import NO_USE_CASE, load_boards, load_identities, load_use_cases  # noqa: E402

ORDER_BENCHMARK = "benchmark"
ORDER_ALPHABETICAL = "alphabetical"
MODEL_FIELDS = ("name", "license", "source_url", "model_access")


def validate_models(models):
    """Return the input list when every entry carries the `--with-license` fields, else raise."""
    if not isinstance(models, list) or not models:
        raise ValueError(
            "The models file holds no list of models. Pass the output of get_model_names.py --with-license"
        )
    for model in models:
        if (
            not isinstance(model, dict)
            or not isinstance(model.get("name"), str)
            or not model["name"]
        ):
            raise ValueError("The models file has an entry without a name")
        missing = [field for field in MODEL_FIELDS if field not in model]
        if missing:
            raise ValueError(
                "The models file has an entry without " + ", ".join(missing) + ": " + model["name"]
            )
    names = [model["name"] for model in models]
    if len(set(names)) != len(names):
        raise ValueError("The models file names a model twice")
    return models


def board_words(board):
    return BOARD_WORDS.get(board, (board or "").replace("_", " "))


def alphabetical(models):
    return sorted(models, key=lambda model: model["name"].lower())


def ordered_models(models, decision):
    """Every input model once: the scored ones first by score, then the rest alphabetically."""
    scores = decision["scores"]
    scored = sorted(
        (model for model in models if model["name"] in scores),
        key=lambda model: (-scores[model["name"]], model["name"].lower()),
    )
    unscored = alphabetical(model for model in models if model["name"] not in scores)
    words = board_words(decision["board"])
    ordered = []
    for position, model in enumerate(scored):
        standing = "highest" if position == 0 else "next-highest"
        ordered.append({**model, "selection_basis": standing + " " + words + " score in this list"})
    for model in unscored:
        ordered.append(
            {**model, "selection_basis": "no " + words + " score (quality unknown, not low)"}
        )
    return ordered


def guidance_text(decision, fallback, count):
    """The sentences the reply gives about the order, with no benchmark name and no score."""
    if not decision["boards"]:
        # The use case names no board (`non_text`): say so, not that a board scores too few models.
        return (
            "No published benchmark this workflow uses measures this task, so the list is in alphabetical order. "
            "An evaluation on your own data shows which model fits best."
        )
    if decision["board"] is None:
        return (
            "The list is in alphabetical order. The published results this workflow uses score too few of these "
            + str(count)
            + " models for this task to order them. An evaluation on your own data shows "
            "which model fits best."
        )
    words = board_words(decision["board"])
    scored = len(decision["scores"])
    text = (
        "The "
        + str(scored)
        + " models with a published "
        + words
        + " result come first, highest first. The other "
        + str(count - scored)
        + " follow in alphabetical order, and their quality is unknown, not low."
    )
    if fallback:
        text = (
            "No published benchmark this workflow uses measures this task, so general knowledge stands in. "
            + text
        )
    return (
        text
        + " The order comes from published results, not from a measurement on your own data. Models next to "
        "each other are not reliably ranked. Your evaluation on your own data ranks them."
    )


def order_record(models, decision, use_case, fallback):
    ordered = (
        ordered_models(models, decision)
        if decision["board"] is not None
        else [
            {**model, "selection_basis": "alphabetical order (no benchmark orders this list)"}
            for model in alphabetical(models)
        ]
    )
    return {
        "use_case": use_case,
        "order": ORDER_BENCHMARK if decision["board"] is not None else ORDER_ALPHABETICAL,
        "fallback": fallback,
        "scored": len(decision["scores"]),
        "count": len(ordered),
        "guidance": guidance_text(decision, fallback, len(ordered)),
        "models": ordered,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Order the fine-tunable model list on the benchmark that measures the use case."
    )
    parser.add_argument(
        "--models-file",
        type=Path,
        required=True,
        help="the output of get_model_names.py --with-license",
    )
    parser.add_argument(
        "--use-case",
        required=True,
        help="a key of references/use-case-benchmarks.md, none included",
    )
    parser.add_argument("--output-file", type=Path, help="also write the ordered list to this file")
    args = parser.parse_args(argv)
    try:
        models = validate_models(json.loads(args.models_file.read_text(encoding="utf-8")))
        use_cases = load_use_cases(REFERENCES_PATH)
        if args.use_case not in use_cases:
            raise ValueError(
                "unknown use case "
                + args.use_case
                + ". Use a key of use-case-benchmarks.md: "
                + ", ".join(use_cases)
            )
        fallback = args.use_case == NO_USE_CASE
        boards = load_boards(
            REFERENCES_PATH,
            keys=use_cases[args.use_case],
            identities=load_identities(REFERENCES_PATH),
        )
        records = [{"model_id": model["name"]} for model in models]
        record = order_record(models, coverage(records, boards), args.use_case, fallback)
        if args.output_file is not None:
            write_cut_file(args.output_file, record)
    except (OSError, ValueError) as error:
        print("Error: " + " ".join(str(error).split()), file=sys.stderr)
        return 1
    print(json.dumps(record, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
