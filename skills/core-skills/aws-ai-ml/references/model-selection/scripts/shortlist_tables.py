"""Read the bundled reference tables that the model-selection scripts join with the saved catalog.

The tables, under the model-selection `references/` directory:
    use-case-benchmarks.md              The map from a use case to the benchmark boards that measure
                                    it, in priority order; the `none` row, for a use case no
                                    board measures, names the board that stands in for one.
    benchmarks/model-ids.md         The map from a model name to its hub id and Bedrock model
                                    id, shared by every benchmark table. The map supplies
                                    identity, not availability.
    benchmarks/<board>.md           One benchmark per file: its title, then rank, model row name,
                                    family, score, and the link where the score is published.
                                    read_board joins the row name to model-ids.md.
    bedrock-model-facts.md          The task, size, context window, license, model type,
                                    languages, and description of each Bedrock model id, the
                                    fields the Bedrock API does not publish (read by
                                    get_catalog.py, not by the shortlist table).
    prioritized-models.md           The prioritized Bedrock models and the pinned SageMaker
                                    models that the shortlist adds beside its regular picks.
    task-providers.md               For each generation and speech use case, the hub tasks that
                                    mark a model for it and the providers the skill lists for it.

A board orders a shortlist only for a use case whose map row names it, so a board never orders a
cut because a model happens to have a score on it. Adding a benchmark is a new board file plus its
key in the rows of the use cases it measures. The prioritized boards (`hle`, `gpqa_diamond`) are
the exception: no use case names them, and they only choose among the prioritized Bedrock
models, so they hold rows for those models alone.

Each reader checks the table header and raises ValueError on a malformed or duplicate row.
The header list in each reader must match the header row of its file: a renamed or reordered
column in the Markdown table changes the reader too. A similar display name never supplies an
id or a score. No table supplies a license: a record's license is its Hub value.
"""

import math
import re
from dataclasses import dataclass
from pathlib import Path

NO_VALUE = "—"
NO_USE_CASE = "none"
USE_CASE_HEADER = ["Use case", "Key", "Benchmarks"]
KEY = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
BOARD_HEADER = ["#", "Model", "Family", "Score", "Source"]


@dataclass(frozen=True)
class Board:
    """One benchmark joined to the id map: `title` is the file's heading (`MMLU-Pro`), `scores`
    maps every hub id and Bedrock model id of a scored row to its score (86.2% -> 86.2), and
    `sources` maps the same ids to the row's source link."""

    key: str
    title: str
    scores: dict
    sources: dict


@dataclass(frozen=True)
class ShortlistTables:
    identities: dict
    boards: tuple


def benchmark_names(boards):
    """The names of the boards as a customer text must not hold them: each board's title and, for a
    `Family: Task` title (`DAYJOB: Finance`), the family alone (`DAYJOB`)."""
    names = []
    for board in boards:
        names.append(board.title)
        if ":" in board.title:
            names.append(board.title.split(":")[0].strip())
    return list(dict.fromkeys(name for name in names if name))


def benchmark_name_pattern(boards):
    """One pattern that finds any board name however its words are joined (`MMLU-Pro`, `MMLU Pro`,
    `mmlu_pro`), as a whole word; None when there is no board."""
    parts = []
    for name in benchmark_names(boards):
        tokens = re.findall(r"[A-Za-z0-9]+", name)
        if tokens:
            parts.append(
                r"(?<![\w-])"
                + r"[\s_\-]*".join(re.escape(token) for token in tokens)
                + r"(?![\w-])"
            )
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None


def table_rows(text):
    """The cells of every table line of a Markdown text, outer pipes removed."""
    rows = [
        line.strip().strip("|").split("|") for line in text.splitlines() if line.startswith("|")
    ]
    return [[cell.strip() for cell in row] for row in rows]


def _body_rows(text, header, table_name):
    rows = table_rows(text)
    if len(rows) < 3 or rows[0] != header:
        raise ValueError("The " + table_name + " has no expected header or rows")
    for row in rows[2:]:
        if len(row) != len(header):
            raise ValueError("The " + table_name + " has a row of the wrong width")
    return rows[2:]


def read_identities(text):
    """{hub id or Bedrock model id: benchmark row name} from model-ids.md."""
    identities = {}
    names = set()
    for row in _body_rows(
        text, ["Model name", "JumpStart Hub Model ID", "Bedrock model ID"], "model id map"
    ):
        if not row[0] or row[0] in names:
            raise ValueError("The model id map has an empty or duplicate name: " + row[0])
        names.add(row[0])
        ids = [cell.strip("`") for cell in row[1:] if cell != NO_VALUE]
        if not ids:
            raise ValueError("The model id map has a row with no id: " + row[0])
        for identifier in ids:
            if not identifier or identifier in identities:
                raise ValueError("The model id map has an empty or duplicate id: " + identifier)
            identities[identifier] = row[0]
    return identities


def _board_score(text):
    try:
        value = float(text.rstrip("%"))
    except ValueError as error:
        raise ValueError("The board has a nonnumeric score: " + text) from error
    if not math.isfinite(value):
        raise ValueError("The board has a nonfinite score: " + text)
    return value


def read_board(text):
    """(title, {row name: (score, source link)}) from one benchmark file (benchmarks/<board>.md).

    The title is the file's `# ` heading. Every row has a score and an https source link; a
    model without a score has no row. Percent scores are read as their number (86.2% -> 86.2);
    a board is compared with itself only, so the unit never matters.
    """
    title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")
    if not title:
        raise ValueError("The board has no title")
    rows = {}
    for row in _body_rows(text, BOARD_HEADER, "board"):
        if not row[1] or row[1] in rows:
            raise ValueError("The board has an empty or duplicate row: " + row[1])
        if not row[4].startswith("https://"):
            raise ValueError("The board has a row without a source link: " + row[1])
        rows[row[1]] = (_board_score(row[3]), row[4])
    return title, rows


def join_board(key, text, identities):
    """The Board of one benchmark file, its rows joined to the id map. A row name the map does not
    hold is an error: a score never attaches to a model by a similar name."""
    title, rows = read_board(text)
    known = set(identities.values())
    unmapped = sorted(name for name in rows if name not in known)
    if unmapped:
        raise ValueError(
            "The board " + key + " has rows with no model-ids.md row: " + ", ".join(unmapped)
        )
    scores = {model_id: rows[name][0] for model_id, name in identities.items() if name in rows}
    sources = {model_id: rows[name][1] for model_id, name in identities.items() if name in rows}
    return Board(key=key, title=title, scores=scores, sources=sources)


def board_file(key):
    return key.replace("_", "-") + ".md"


def read_use_cases(text):
    """{use-case key: (board key, ...)} from use-case-benchmarks.md, in the table's order. A row
    names each board at most once. A row whose cell is NO_VALUE names none (`non_text`: no bundled
    benchmark measures a model that reads or writes something other than text), so no board orders
    its cut. Every other row, the `none` row included, names at least one."""
    use_cases = {}
    for row in _body_rows(text, USE_CASE_HEADER, "use-case map"):
        key = row[1].strip("`")
        if not KEY.match(key) or key in use_cases:
            raise ValueError("The use-case map has a malformed or duplicate key: " + row[1])
        if row[2].strip() == NO_VALUE and key != NO_USE_CASE:
            use_cases[key] = ()
            continue
        cells = [cell.strip().strip("`") for cell in row[2].split(",")]
        if (
            not cells
            or any(not KEY.match(cell) or cell == NO_USE_CASE for cell in cells)
            or len(set(cells)) != len(cells)
        ):
            raise ValueError("The use-case map row " + key + " has a malformed or duplicate board")
        use_cases[key] = tuple(cells)
    if NO_USE_CASE not in use_cases:
        raise ValueError("The use-case map has no none row")
    return use_cases


def load_use_cases(references_dir):
    return read_use_cases(
        (Path(references_dir) / "use-case-benchmarks.md").read_text(encoding="utf-8")
    )


def mapped_boards(use_cases):
    """Every board key the use-case map names, once, in first-mention order."""
    return tuple(dict.fromkeys(board for boards in use_cases.values() for board in boards))


def load_identities(references_dir):
    return read_identities(
        (Path(references_dir) / "benchmarks" / "model-ids.md").read_text(encoding="utf-8")
    )


def load_boards(references_dir, keys=None, identities=None):
    """The Boards of `keys`, in that order (every board the use-case map names when `keys` is
    None), joined to the id map of one `references/` directory."""
    root = Path(references_dir)
    keys = mapped_boards(load_use_cases(root)) if keys is None else keys
    identities = load_identities(root) if identities is None else identities
    return tuple(
        join_board(
            key, (root / "benchmarks" / board_file(key)).read_text(encoding="utf-8"), identities
        )
        for key in keys
    )


BEDROCK_FACTS_HEADER = [
    "Model",
    "Bedrock model ID",
    "Task",
    "Size",
    "Context window",
    "License",
    "Model type",
    "Languages",
    "Description",
]
BEDROCK_FACT_FIELDS = (
    "tasks",
    "size",
    "context_window",
    "license",
    "model_type",
    "languages",
    "description",
)


def _list_cell(cell):
    return [value.strip() for value in cell.split(",") if value.strip()]


def read_bedrock_facts(text):
    """{Bedrock model id: facts} from bedrock-model-facts.md.

    Each facts object has the keys of BEDROCK_FACT_FIELDS: `tasks` and `languages` are lists
    (empty for a blank cell), the scalar fields are strings or None for a blank cell. Values are
    kept as written; the table uses the hub's keyword spellings. `description` is the one
    free-text field: the sentence rank_by_proximity.py searches for the user's terms, the way
    Hub Search reads a hub model's card.
    """
    facts = {}
    for row in _body_rows(text, BEDROCK_FACTS_HEADER, "Bedrock facts table"):
        model_id = row[1].strip("`")
        if not row[0] or not model_id or model_id in facts:
            raise ValueError("The Bedrock facts table has an empty or duplicate row: " + model_id)
        facts[model_id] = {
            "tasks": _list_cell(row[2]),
            "size": row[3] or None,
            "context_window": row[4] or None,
            "license": row[5] or None,
            "model_type": row[6] or None,
            "languages": _list_cell(row[7]),
            "description": row[8] or None,
        }
    return facts


def load_bedrock_facts(references_dir):
    """The Bedrock facts of one model-selection `references/` directory, or {} when the file is absent."""
    path = Path(references_dir) / "bedrock-model-facts.md"
    if not path.exists():
        return {}
    return read_bedrock_facts(path.read_text(encoding="utf-8"))


PRIORITIZED_BEDROCK_HEADER = ["Model", "Bedrock model ID", "Provider", "Group"]
PRIORITIZED_SAGEMAKER_HEADER = ["Order", "Model", "JumpStart Hub Model ID", "Provider"]


@dataclass(frozen=True)
class PrioritizedModel:
    model_id: str
    model_name: str
    provider: str
    group: int = 1


@dataclass(frozen=True)
class PrioritizedModels:
    """The models of prioritized-models.md: `bedrock` are the prioritized Bedrock models a reasoning
    score picks from, in file order, each with its `group` (1 before 2); `sagemaker` are
    the pinned hub models, in their `Order`. Group 1 holds the providers' current state-of-the-art
    models on Bedrock, group 2 the newest models of the other providers."""

    bedrock: tuple
    sagemaker: tuple


def _section(text, heading):
    """The text under one `## ` heading, up to the next `## ` heading."""
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip() == heading
            continue
        if inside:
            lines.append(line)
    if not lines:
        raise ValueError("The prioritized models file has no " + heading + " section")
    return "\n".join(lines)


def read_prioritized(text):
    """The PrioritizedModels of prioritized-models.md: a `## Bedrock` and a `## SageMaker` section,
    one table each. An id appears once."""
    seen = set()

    def check(name, model_id):
        if not name or not model_id or model_id in seen:
            raise ValueError(
                "The prioritized models file has an empty or duplicate row: " + (model_id or name)
            )
        seen.add(model_id)

    bedrock = []
    for row in _body_rows(
        _section(text, "Bedrock"), PRIORITIZED_BEDROCK_HEADER, "prioritized Bedrock table"
    ):
        model_id = row[1].strip("`")
        check(row[0], model_id)
        if row[3] not in ("1", "2"):
            raise ValueError(
                "The prioritized Bedrock table has a group other than 1 or 2: " + row[3]
            )
        bedrock.append(
            PrioritizedModel(
                model_id=model_id, model_name=row[0], provider=row[2], group=int(row[3])
            )
        )
    sagemaker = []
    for row in _body_rows(
        _section(text, "SageMaker"), PRIORITIZED_SAGEMAKER_HEADER, "prioritized SageMaker table"
    ):
        model_id = row[2].strip("`")
        check(row[1], model_id)
        if not row[0].isdigit():
            raise ValueError("The prioritized SageMaker table has a nonnumeric order: " + row[0])
        sagemaker.append(
            (int(row[0]), PrioritizedModel(model_id=model_id, model_name=row[1], provider=row[3]))
        )
    orders = [order for order, _ in sagemaker]
    if len(set(orders)) != len(orders):
        raise ValueError("The prioritized SageMaker table repeats an order")
    return PrioritizedModels(
        bedrock=tuple(bedrock),
        sagemaker=tuple(entry for _, entry in sorted(sagemaker, key=lambda item: item[0])),
    )


def load_prioritized(references_dir):
    return read_prioritized(
        (Path(references_dir) / "prioritized-models.md").read_text(encoding="utf-8")
    )


TASK_PROVIDERS_HEADER = ["Key", "Hub tasks", "Providers"]
_SPELLING = re.compile(r"`([^`]+)`")


@dataclass(frozen=True)
class TaskProviders:
    """One row of task-providers.md: the hub task tags that mark a model for the use case, and the
    providers the skill lists for it, as the catalog spells them."""

    key: str
    tasks: tuple
    providers: tuple


def read_task_providers(text):
    """{use-case key: TaskProviders} from task-providers.md. A row names at least one hub task and one
    provider, each provider by its catalog spelling in backticks, and a key appears once."""
    rows = {}
    for row in _body_rows(text, TASK_PROVIDERS_HEADER, "task providers table"):
        key = row[0].strip("`")
        tasks = tuple(task.strip().lower() for task in row[1].split(",") if task.strip())
        providers = tuple(_SPELLING.findall(row[2]))
        if not KEY.match(key) or key in rows or not tasks or not providers:
            raise ValueError("The task providers table has a malformed or duplicate row: " + row[0])
        rows[key] = TaskProviders(key=key, tasks=tasks, providers=providers)
    return rows


def load_task_providers(references_dir):
    return read_task_providers(
        (Path(references_dir) / "task-providers.md").read_text(encoding="utf-8")
    )


BEDROCK_LATENCY_HEADER = ["Rank", "Model", "Bedrock model ID"]


def read_bedrock_latency_rank(text):
    """{Bedrock model id: rank} from bedrock-latency-rank.md, 1 the fastest. The ranks run 1, 2, 3, ...
    without a gap or a repeat, and an id appears once."""
    ranks = {}
    for row in _body_rows(text, BEDROCK_LATENCY_HEADER, "Bedrock latency rank table"):
        model_id = row[2].strip("`")
        if not row[0].isdigit() or not row[1] or not model_id or model_id in ranks:
            raise ValueError(
                "The Bedrock latency rank table has a bad or duplicate row: " + (model_id or row[1])
            )
        ranks[model_id] = int(row[0])
    if sorted(ranks.values()) != list(range(1, len(ranks) + 1)):
        raise ValueError(
            "The Bedrock latency rank table's ranks do not run 1, 2, 3, ... without a gap or a repeat"
        )
    return ranks


def load_bedrock_latency_rank(references_dir):
    return read_bedrock_latency_rank(
        (Path(references_dir) / "bedrock-latency-rank.md").read_text(encoding="utf-8")
    )


def load_tables(references_dir):
    """The ShortlistTables of one model-selection `references/` directory."""
    root = Path(references_dir)
    identities = load_identities(root)
    return ShortlistTables(
        identities=identities,
        boards=load_boards(root, identities=identities),
    )
