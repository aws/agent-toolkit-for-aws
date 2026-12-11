# Reporting — migration status report

> AI-facing knowledge: how to aggregate every phase's artifacts into a single report.

## Purpose

Roll up the per-phase `result/` artifacts into one customer-facing migration report at
`output/reporting/result/migration_report.md` (plus optional `.json` for machines / `.html` for
sharing). The report answers: what was migrated, how much was automated, what passed validation,
how performance compares, and what manual work remains.

## Inputs (the data contracts it aggregates)

| Phase | Artifact | What the report pulls |
|-------|----------|------------------------|
| Discovery | `discovery/result/inventory.json` | object counts by type, total tables/rows/size |
| Conversion | converted DDL/SQL/RSQL + `conversion/result/manual_review.json` | objects converted, confidence scores, manual-review backlog |
| Data migration | `data_migration/result/migration_manifest.json` | tables loaded, row counts, bytes, per-table status |
| Validation | `validation/result/validation_report.json` | per-table pass/warning/fail, mismatches |
| Performance | `performance/result/perf_baseline.json`, `perf_compare.json`, `sizing_recommendation.json` | TD vs RS runtimes, regressions; the deployment option and target size (nodes or RPUs) |

Read whatever artifacts exist (a partial run still produces a partial report — note missing phases
rather than failing).

## Report sections

1. **Executive summary** — scope (databases/objects/rows), **% automated**
   (`objects_converted ÷ (objects_converted + objects_manual)`; schema-gap objects are left out of
   the denominator and reported as their own count; exact formula below), validation pass rate,
   headline perf delta, count of open manual items.
2. **Discovery** — inventory snapshot (objects by type, largest tables).
3. **Conversion** — converted vs flagged, confidence distribution, unconvertible kinds
   (function/trigger/join-index). Pull the backlog from `manual_review.json`.
4. **Data migration** — tables migrated, total rows/bytes, failures (from the manifest).
5. **Validation** — pass/fail per table, summary of mismatches and tolerances applied.
6. **Performance** — per-query and aggregate TD→RS deltas; call out regressions.
7. **Manual-review backlog** — consolidated list (construct, location, suggested fix, owner)
   sourced from conversion confidence + flagged items.
8. **Risks & next steps** — anything blocking cutover.

## `migration_report.json` (machine-readable shape)

```json
{
  "generated_at": "ISO-8601",
  "scope": {"databases": 2, "tables": 31, "rows": 19500000},
  "summary": {
    "objects_total": 0, "objects_converted": 0, "objects_manual": 0, "schema_gaps": 0,
    "pct_automated": 0.0,
    "validation_pass_rate": 0.0, "manual_review_items": 0,
    "perf_delta_pct_median": 0.0
  },
  "phases": {
    "discovery":   {"status": "complete", "artifact": "discovery/result/inventory.json"},
    "conversion":  {"status": "complete", "converted": 0, "flagged": 0, "low_confidence": 0},
    "data_migration": {"status": "complete", "tables_loaded": 0, "tables_failed": 0, "rows": 0},
    "validation":  {"status": "complete", "tables_passed": 0, "tables_failed": 0},
    "performance": {"status": "complete", "regressions": 0}
  },
  "manual_review": [
    {"object": "db.proc_x", "construct": "RESET WHEN", "confidence": 0.7, "suggestion": "…"}
  ],
  "risks": []
}
```

## How automation % + backlog roll up

- The conversion phase assigns a **confidence score** (per the rubric in
  `conversion-rules.md`) and **manual-review items** per object. Count an object as "automated"
  when confidence is high **and** it has zero manual-review items **and** it isn't an
  unconvertible kind **and** it isn't a schema-gap object (next bullet) — a gap surfaces at
  `EXPLAIN`/replay time, *after* the confidence score was assigned, so the confidence test on its
  own cannot filter one out.
- **Schema gaps are not conversion failures.** A statement that fails `EXPLAIN` with
  `relation … does not exist` / `column … does not exist` is blocked by missing or undeployed DDL,
  not by the conversion. Report these as a separate `schema_gaps` count, route them to the DDL
  backlog, and **exclude them from the `pct_automated` denominator** — otherwise a data-model gap
  reads as a conversion defect and the automation figure understates what the rules achieved. State
  the count explicitly so nothing is hidden by the exclusion.
- **The exact formula, so the figure is reproducible.** `objects_total` counts **every** object the
  conversion phase attempted, schema-gap objects included. It is not the discovery inventory count:
  objects the conversion never attempts, such as those in system databases (`is_system` in
  `inventory.json`) or in databases outside the migration's scope, are excluded. Put every
  attempted object in exactly one of three buckets, assigned **in this order**, so the ratio cannot
  exceed 100%:

  ```
  schema_gaps        -- blocked by missing/undeployed DDL; classified FIRST, before the automated test
  objects_converted  -- of what remains: high confidence, zero manual-review items, convertible kind
  objects_manual     -- every other attempted object

  objects_total = schema_gaps + objects_converted + objects_manual   -- assert before printing
  pct_automated = objects_converted / (objects_converted + objects_manual)
  ```

  Classifying gaps first is what keeps the figure honest. A schema-gap object can satisfy the
  automated test on its own, so if it were also counted in `objects_converted` it would be counted
  twice: the three buckets would sum past `objects_total`, and the assertion above catches that.
  Worked through with 10 objects (2 gaps, 5 clean conversions, 3 manual): the right figure is
  `5 / (5 + 3)` = **62.5%**. Double-counting the 2 gaps makes it `7 / (7 + 3)` = 70%, and the
  buckets sum to 12, not 10. Computing the same double count as `converted / (objects_total -
  schema_gaps)` gives `7 / 8` = 87.5%, and it can pass 100%. Two further consequences worth stating:
  `objects_converted + objects_manual` is the number to print beside the percentage (a bare
  `pct_automated` invites the reader to recompute it against `objects_total` and get a different
  answer), and when every object is a schema gap the denominator is zero — report `pct_automated` as
  `null` with the `schema_gaps` count, not `0.0`, because "nothing converted" and "nothing was
  convertible yet" are different findings. Note `objects_manual` counts **objects** while
  `manual_review_items` counts items: one object can carry several.
- The **backlog** = union of all objects with manual-review items or below the confidence threshold,
  carrying the construct + suggested fix straight from the conversion output (`manual_review.json`) — that's the actionable
  to-do list for the team.

## Generation notes

- The AI generates the report script/templating at runtime; this doc is the **structure + contract**,
  not code.
- Keep numbers traceable: every figure should be derivable from a named artifact above.

## TODO / extend

- `manual_review.json` schema is defined in `conversion-rules.md` (producer). The report reads its `items[]` (object, object_kind, construct, suggested_rewrite, confidence, status) + `summary` for the backlog and % automated.
- Add an HTML template once a sample full run exists.
