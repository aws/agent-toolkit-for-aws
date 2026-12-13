---
_fragment: sheet
_of_phase: workshop
_contributes:
  - scenarios/index.json
---

# Workshop assumption sheet

Show only bounded knobs that preserve the frozen resource set: target region, availability, compute management model, cost posture, CPU architecture, and a confirmed selector preference that does not bypass an eliminator. Never offer an AWS product directly for database, disk, worker, cron, or Workflow decisions; the inner selector recomputes the winner.

Show baseline and active scenario, changed preference paths, like-for-like and Balanced known-cost floors, the Premium and Optimized totals, unpriced-line count, the right-sizing delta, and recommendation outcome. A listed Region is repriced with the family and line factors (`pricing-mode.md` Step 0c): the sheet says "us-east-1 rates × the <region> factor" and the estimate carries a `region_note`. A Region the table does not list stays on us-east-1 rates with the mismatch stated. Do not invent a multiplier. `calculator_url` is always null. Offer Apply and reprice, Compare, Exit, or explicit full-Clarify re-entry.
