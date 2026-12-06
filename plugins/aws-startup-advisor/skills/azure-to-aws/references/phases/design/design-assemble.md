---
_assemble: assemble-design
_of_phase: design
_reads:
  - infra (fragment contribution)
_produces:
  - aws-design.json
  - { file: region-availability.json, _when: "an infra route is active (azure-resource-inventory.json exists) and aws-design.json services[] is non-empty" }
---

# Design — Assemble Design

> **Assembler unit.** The single creator of `aws-design.json` and the owner of its
> final contract. See `design.md` for how it is composed into the phase.

## Assembly rules

0. **AI-only run (the infra fragment did not run because
   `azure-resource-inventory.json` is absent): do not write `aws-design.json` at
   all.** There is no infra to design, so an empty or placeholder file would
   misrepresent a route that was never run. `design.md` § Step: AI track then
   provides `aws-design-ai.json`, and the postconditions do not require
   `aws-design.json` on this route (see `design.md`'s AI-only postcondition).
1. Merge fragment contributions into one `aws-design.json`.
2. **Cluster-level fields come first in the artifact and first in the report**:
   `pattern_id`, `target_architecture`, the cluster `rationale`, and the constraint
   set the pattern imposed. Per-resource rows follow.
3. Per-resource rows carry `azure_id` and `azure_type` — not a Terraform address.
   The ARM resource ID is a better stable address: it embeds subscription and
   resource group, so one field supplies the cluster key, the environment scope, and
   uniqueness with no derivation.
4. Set `confidence` per row from the tier that produced it, and record
   `rubric_applied` when pass 2 ran.
5. Check regional availability by running `references/vendored/region/region-availability.md`
   on the final design: it writes `region-availability.json` from the catalog's exact names and
   never reports a service as available on a cfn answer alone. An empty `services[]` writes nothing and deletes any `region-availability.json` an earlier run left. A `blocked` verdict is told to
   the user with the offer to change Region or drop the service, and Generate stops on it; an
   `unverified` verdict does not stop anything. Feature parity stays a non-blocking warning.
6. Re-check the invariant before writing: no `deterministic` row's `aws_service` was
   changed by a pattern constraint. Verify it against
   `knowledge/design/fast-path-services.json` rather than from memory — every row
   labelled `deterministic` must name a canonical type present in `direct_mappings`,
   and its `aws_service` must equal that row's `aws_service` or one of its
   `alternatives[]`.
7. `deferred[]` entries carry no `confidence` field; `services[]` entries always do.
8. **Write the artifact even when the phase is going to fail its gate.** A STOP from
   the unknown-type policy, or a `pending_rubric[]` from a missing category file, still
   produces `aws-design.json` — carrying everything that WAS determined, plus the
   `halt` object naming what blocked. The gate then fails on its own merits. Discarding
   the work would make the user re-run the whole phase to learn one missing table row,
   and would hide which resources were already fine.

## Report shape

The customer-facing report leads with cluster-level rationale, not a 40-row mapping
table. Per-resource rows move to an appendix. This is the visible payoff of the
holistic goal, and it is the part a customer actually reads. An `unclassified`
pattern is a required fallback, not a failure — but it must be flagged so the output
does not overclaim architectural insight it does not have.

## Status — implemented

Writes `aws-design.json`. `aws-design-ai.json` comes from `design.md` § Step: AI track.
`patterns.md` is not on disk, so cluster `pattern_id` stays `unclassified` with
`pattern_status: "catalog_absent"`.
