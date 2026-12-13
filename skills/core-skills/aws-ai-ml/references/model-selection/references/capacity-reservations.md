# Reserved-Capacity Filter in Model Selection

Narrows the deploy candidates to models that can run on reserved SageMaker capacity
(a training plan or an ML reservation) that the user wants to deploy onto. Model
selection never asks about reserved capacity. `model-deployment` asks at deploy
time, resolves the reservation, and, when the JumpStart base model being deployed
cannot run on the reserved instance type, returns to `select-for-deployment.md`
with the reservation so the user can pick a model that fits. When the user explicitly
asks, during model selection, to see only models that fit their reserved capacity (a
training plan or an ML reservation), resolve it before catalog discovery with `model-deployment/references/reserved-capacity.md` Step 2 (the same steps
deployment runs) and apply this filter; record the block so deployment does not ask again. A
passing mention of a reservation is not that request: continue normal selection.

This filter applies only to SageMaker JumpStart hosting. A Bedrock-hosted model has
no instance to reserve; in a mixed list, a Bedrock record is neither filtered out
nor marked as fitting.

## Input

The `capacity_reservation` block that `model-deployment` passes back:

```
capacity_reservation:
  kind: training_plan   # or ml_reservation
  arn: <training-plan/... or ml-reservation/... ARN>
  region: <region>
  instance_types: [<ml.* types>]
```

The types are already `ml.`-prefixed; use them as returned. When the block is absent
or `none`, make no change.

## Filter the candidates by reserved instance types

When a `capacity_reservation` block is present, narrow the candidates to models
that can run on `capacity_reservation.instance_types`, reading each model's
**inference / hosting** instance types.

The catalog snapshot from `get_deployable_models.py` does **not** carry
instance-type data — instance types come only from a per-model
`describe-hub-content` call. The content type is the one `get_model_details.py`
(`../overview.md` Step 4a) resolves: `ModelReference` for a curated model in a private
hub, `Model` in `SageMakerPublicHub`:

```bash
aws sagemaker describe-hub-content \
    --hub-name <hub> --hub-content-type <hub_content_type> \
    --hub-content-name <model-id> --region <region>
```

So this is a **post-filter on the candidate list**, applied in
`select-for-deployment.md` after the normal filters have narrowed the catalog to a
presentable list (≤20), NOT a catalog-wide pre-filter (that would need a
`describe-hub-content` call for every model in the Hub).

Apply it in `select-for-deployment.md` Step 4, before presenting candidates.

1. For each candidate model, collect its supported instance types from
   `describe-hub-content`, using the field set for the current path:
   - **Labeled configs present** (deploy path, model has `InferenceConfigs`): take
     each config's matched-component `DefaultInferenceInstanceType`
     (`InferenceConfigComponents[<component>].DefaultInferenceInstanceType`, the
     component named by that config's `ComponentNames` — it is NOT a field on the
     `InferenceConfigs[]` entry itself) plus every instance-type key
     under each config's `BenchmarkMetrics`. `SupportedInferenceInstanceTypes` is
     often empty/absent for these models, so do NOT rely on the top-level list
     alone here, or every labeled-config model is wrongly dropped (a false
     zero-match).
   - **No labeled configs** (deploy path): take the top-level
     `SupportedInferenceInstanceTypes`.
   - **Always, regardless of branch:** also fold in any
     `HostingInstanceTypeVariants.Variants` keys when present — they
     list extra supported instances, and a model whose only match for a reserved
     family comes from a variant key would otherwise be wrongly dropped.

   Merge everything into one deduplicated supported set. Keep both the full
   `ml.<family>.<size>` types AND the family-only keys (e.g. a bare `g5`); do not
   discard the family-only keys — a model whose only g5 support is a bare `g5` key
   runs on g5 instances generally, but (see the match step) that is an
   *unconfirmed* fit for a specific reserved size, not a guaranteed one.
2. **Match** the candidate's supported set against
   `capacity_reservation.instance_types` with this exact algorithm (plain string
   intersection is NOT enough — `g5` and `ml.g5.12xlarge` are unequal strings):
   - Every reserved type is already in `ml.<family>.<size>` form (the SageMaker
     APIs `model-deployment` read them from return `ml.` form); derive its family = the
     segment between `ml.` and the first `.` after it (e.g. `ml.g5.12xlarge` →
     family `g5`).
   - For each supported entry: if it is a full `ml.<family>.<size>` type, it
     matches when it equals a reserved type exactly. If it is a family-only key
     (`g5`) or an `ml.<family>` key with no size, it matches when its family
     equals any reserved type's family.
   - **Size matters for full types.** A full supported type matches only on an
     exact string equal — `ml.g5.2xlarge` does NOT match a reserved
     `ml.g5.24xlarge`, even though both are the `g5` family, because a model
     that only lists `ml.g5.2xlarge` cannot run on a 24xlarge reservation. Only
     a bare family key (`g5`) promotes to family-level matching.
   - **A family-only match is NOT a confirmed fit.** This is the crucial
     distinction once a reservation is in play: a reservation is for a **specific
     size** (`ml.g5.24xlarge`), and the user can only use the reserved capacity if
     the endpoint lands on that exact size. A bare-family (`g5`) match only tells
     us the model runs on *some* g5 — the catalog does not say it supports the
     reserved size specifically. So classify each kept model:
     - **Confirmed fit** — a full supported type equals a reserved type exactly
       (`ml.g5.24xlarge` in both). The reserved capacity is usable.
     - **Unconfirmed (possible) fit** — the only match is a bare family key, with
       no concrete reserved-size type in the model's supported set. The model
       likely runs on the reserved size but the catalog does not confirm it.
   - **Keep** the candidate if it is a confirmed OR an unconfirmed fit; drop it
     otherwise. **Never present an unconfirmed fit as a guaranteed one** — surface
     it with the fitting reserved type(s) AND a plain "catalog does not confirm
     this exact size" flag, so the user is not told a model fits their reservation
     when deployment on the reserved size is not actually verified. Show both tiers,
     each labelled, with confirmed fits listed before unconfirmed ones and script
     order kept within each tier (the one exception to `select-for-deployment.md`'s
     script-order rule).
3. Present the kept models as usual, and for each one surface which reserved
   instance type(s) it fits AND whether the fit is **confirmed** (exact-size
   support) or **unconfirmed** (family-only) — leave the rendering to the host.
4. If **zero** candidates fit the reservation, do not silently show an empty
   list. Tell the user plainly that none of the models matching their other
   constraints can run on their reserved instance type(s) (quote the actual
   reserved types), and offer to search across all models while keeping the
   reservation noted for deployment. Wait for their choice.

Because this filter needs one `describe-hub-content` call per candidate, bound the
calls: on a matched set already ≤20, filter the whole set. On a larger set, walk it
newest-first, **collecting confirmed fits first** — keep scanning newest-first
until either **20 confirmed fits** are collected, the matched set is exhausted, or
the **hard scan cap of 40 candidates examined** is reached, whichever comes first,
then backfill any remaining display slots with the newest unconfirmed fits already
seen. The confirmed-first early-stop (20 confirmed) deliberately keeps scanning
past the first 20 *fitting* models when those early fits are unconfirmed, so a
confirmed-fit model deeper in the list is not skipped in favour of 20 shallow
family-only fits. The **hard scan cap of 40** (scan **at most 40 candidates**) bounds the
`describe-hub-content` calls so a large matched set with scarce confirmed fits
cannot balloon into a per-candidate call across the whole set. Never
describe-hub-content the entire Hub up front.

**Report the honest result of the bounded scan — never a fixed "20" claim.** The
cap bounds how many candidates you *scan*, not how many *fit*, so the fitting
result can be far fewer than 20 (it could be 7). Say how many total matched the
other constraints, and present however many actually fit. If the **hard scan cap
stopped the walk before the matched set was exhausted**, say the shown models are
the ones that fit among the newest ~40 you checked and offer to keep scanning
deeper ("...among the newest ~40 I checked — want me to keep looking?"); if the
walk **exhausted the matched set**, say the fitting list is complete. Do not
promise "20 models" — a small fitting result must never be dressed up to meet a
count that was never guaranteed.

## Hand-off

Carry the `capacity_reservation` block unchanged into the `select-for-deployment.md`
Step 6 hand-off, so `model-deployment` deploys the chosen model onto the same
reservation. When the block is absent or `none`, hand off `capacity_reservation: none`.
