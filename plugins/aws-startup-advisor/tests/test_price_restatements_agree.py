"""Prices that two shared AI references both state must be the same number.

Two rates are written in more than one shared file, and a refresh that edits one copy
leaves the other stale without any other check noticing:

- The Stability AI per-image prices are in `bedrock-pricing-cache.md` (the pricing
  source) and again in the image-generation table of `ai-model-lifecycle.md`. The
  `imagen-*` row of the Pricing Comparison table in `ai-gemini-to-bedrock.md` states the
  Stable Image Core and Stable Image Ultra prices a third time.
- The Gemini 4 Argon source rate is in `source-provider-pricing.md` (the pricing source)
  and again in the Pricing Comparison table of `ai-gemini-to-bedrock.md`.

Each test reads the pricing source and requires the second file to carry the same rate.
"""

from __future__ import annotations

import re
from pathlib import Path

SHARED_AI = Path(__file__).resolve().parents[1] / "skills" / "shared" / "ai"
CACHE = SHARED_AI / "bedrock-pricing-cache.md"
LIFECYCLE = SHARED_AI / "ai-model-lifecycle.md"
SOURCE_PRICING = SHARED_AI / "source-provider-pricing.md"
GEMINI_GUIDE = SHARED_AI / "ai-gemini-to-bedrock.md"

STABILITY_MODELS = ("Stable Image Ultra", "Stable Diffusion 3.5 Large", "Stable Image Core")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _row(path: Path, first_cell: str) -> list[str]:
    rows = [_cells(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith("|")]
    matches = [row for row in rows if row[0] == first_cell]
    assert len(matches) == 1, f"{path.name}: expected one row for {first_cell!r}, found {len(matches)}"
    return matches[0]


def _dollars(cell: str) -> list[float]:
    return [float(value) for value in re.findall(r"\$(\d+(?:\.\d+)?)", cell)]


def test_stability_image_prices_match_between_cache_and_lifecycle_table() -> None:
    for model in STABILITY_MODELS:
        cache_price = _dollars(_row(CACHE, model)[2])
        lifecycle_price = _dollars(_row(LIFECYCLE, model)[2])
        assert len(cache_price) == 1, f"{model}: bedrock-pricing-cache.md price cell has no single dollar amount"
        assert lifecycle_price == cache_price, (
            f"{model}: ai-model-lifecycle.md says {lifecycle_price}, bedrock-pricing-cache.md says {cache_price}"
        )


def test_imagen_row_of_gemini_guide_states_the_cache_prices_for_core_and_ultra() -> None:
    row = _row(GEMINI_GUIDE, "imagen-*")
    core_price = _dollars(_row(CACHE, "Stable Image Core")[2])
    ultra_price = _dollars(_row(CACHE, "Stable Image Ultra")[2])
    assert row[2] == "Stable Image Core", f"imagen-* row no longer targets Stable Image Core: {row[2]!r}"
    assert _dollars(row[3]) == core_price, (
        f"imagen-* row: guide says Stable Image Core costs {_dollars(row[3])}, bedrock-pricing-cache.md says {core_price}"
    )
    ultra_in_guide = [float(v) for v in re.findall(r"Ultra \$(\d+(?:\.\d+)?)/img", row[4])]
    assert ultra_in_guide == ultra_price, (
        f"imagen-* row: guide says Stable Image Ultra costs {ultra_in_guide}, bedrock-pricing-cache.md says {ultra_price}"
    )


def test_gemini_4_argon_rate_matches_between_source_pricing_and_gemini_guide() -> None:
    pairs = (
        ("Gemini 4 Argon (Global endpoint / Developer API)", "Gemini 4 Argon (Developer API / Vertex AI Global endpoint)"),
        ("Gemini 4 Argon (Vertex AI non-global / regional endpoint)", "Gemini 4 Argon (Vertex AI regional endpoint)"),
    )
    guide_rows = [_cells(ln) for ln in GEMINI_GUIDE.read_text(encoding="utf-8").splitlines() if ln.startswith("|")]
    for source_label, guide_label in pairs:
        source = _row(SOURCE_PRICING, source_label)
        source_rate = [float(source[1]), float(source[2])]
        rows = [row for row in guide_rows if row[0] == guide_label]
        assert rows, f"ai-gemini-to-bedrock.md has no Pricing Comparison row for {guide_label!r}"
        for row in rows:
            # The current rate is the first input / output pair in the cell; an earlier rate may follow in parentheses.
            assert _dollars(row[1])[:2] == source_rate, (
                f"{guide_label}: guide says {_dollars(row[1])[:2]}, source-provider-pricing.md says {source_rate}"
            )
