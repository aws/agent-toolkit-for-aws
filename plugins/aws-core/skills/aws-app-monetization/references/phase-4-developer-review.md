# Phase 4: Developer Review (the recommendation IS the review — not a separate step)

## Contents

- [Goal](#goal)
- [CRITICAL CONSTRAINT](#critical-constraint)
- [Presentation Format](#presentation-format)
- [Handling Edits](#handling-edits)
- [What-If Mode](#what-if-mode)
- [Guardrails](#guardrails)
- [On Approval](#on-approval)
- [Output Model](#output-model)

## Goal

These are the **presentation + approval mechanics for the recommendation (Phase 3)** — they run *at* the recommendation, not as a later step. There is **no separate review** after the recommendation: present it clearly, iterate on feedback, and get explicit approval before proceeding to Configure. A second pass through here happens only when the optional cost check ran after the first recommendation (re-present the cost-calibrated version) or the developer asked for edits. When the developer said yes to it in the pricing questions (Phase 3 §1.0, question 5), it ran before the first recommendation, so there is no second pass for it.

> **Review is the gate (hard rule).** This is the single stop: do **not** proceed to Configure/Inject until the developer explicitly approves. **The instant they approve, proceed to Configure**; nothing else runs first. While iterating on feedback, stay here (don't move on). There is no status board.
>
> **No status board.** The approval decision is a conversation step only — do not print a status board or emit a separate signal; proceed on the developer's choice.

## CRITICAL CONSTRAINT

**MUST NOT proceed to Phase 5 without the developer explicitly approving.** The rendered block ends with plain choices (**Check costs** while AWS costs are estimated, **Change something**, **Compare similar apps' pricing** while comparable pricing is not opted in, **Show how this was calculated**, **Set up these plans**) and "Nothing is created until you choose **Set up these plans**." It names one approval choice and does not print "no" (a printed "no" read as "stop using the tool"). Stopping is still always available and needs no special word.

**What "Set up these plans" approves — and what it does not.** **Set up these plans** (or "go") approves only the pricing configuration shown: the plans, metrics, prices, quotas, uncapped overage rates, and any third-party cost amounts the developer confirmed. It does **not** authorize cross-account cost-data access, infrastructure cost tracking, seller or merchant registration, legal-entity or tax details, payment onboarding, or any other AWS permission. Do not bundle any of those into the pricing approval or ask for them here; Phase 5 explains each and asks for its own explicit confirmation immediately before the action.

**"no", "stop" or "not now" (or any clear decline) ends the flow: nothing is configured.** Keep the recommendation and `inputs.json` under `.monetize/` so the developer can resume or edit later, and say so in one line. Do not re-pitch the price.

Phrases that count as approval:

- "Set up these plans" / "set them up" / the choice's number in the list
- "go" / "go ahead"
- "approve" / "approved"
- "looks good" / "lgtm"
- "proceed" / "ship it"
- "yes" (in response to "shall I proceed?")

Phrases that do NOT count:

- Silence (wait for response)
- "maybe" / "I think so"
- Asking a question about the recommendation

---

## Presentation Format

The developer sees **one** engine-rendered Markdown block, printed **verbatim** (Phase 3 Section 1.4 lists its sections): the answer first, the inputs it rests on beneath it, one list of next actions at the end. There is no assumptions-only message before the price, and you add no formatting of your own.

1. **The recommendation** (from `GetPlanRecommendation`): the title and bold headline (structure · price · verdict · confidence); the plans table with the recommended plan in bold (additional use "$X per unit, no cap", "Blocked", or no overage on an unlimited plan; Free / Pro / Max / Pay as you go / credit pack / annual as applicable); "Why this recommendation" bullets; "Your economics" as one table (price, cost to serve, margin, break-even) with the price at each margin the developer named and the verdict with its reason, all for reference ("These are for reference; you set the price." - never a floor or a minimum); with comparables, the competitors that moved the price, each priced in this app's unit; and the confidence label with its reason as the summary prints it ("Confidence: MEDIUM - ..."; never change the label or show it without the reason).
2. **"Important inputs behind this recommendation"**, in the same block: only what the developer can judge, each with a plain source (Your answer / Measured / From code / Estimate / Rule / Public source): who pays, what customers pay for, how customers use the app, typical usage, customer value, costs and whether they are complete, the main alternative, the comparables decision, plan choices the developer set (Free, Max, annual, a stated pricing model), and market size only when fixed costs are a large share of the cost to serve (the only case where it can move the price) or when it decides the verdict. The rows most likely to be off carry ⚠️. A customer-types table appears only when two or three types were modeled. Every row maps to a field in `.monetize/inputs.json`; correcting one is a field change followed by a re-run (Phase 3 Section 4). The API cannot tell whose number a value is, so minutes saved, the hourly rate and the market size read Estimate even when the developer gave them. When `sources` marks any of them `"developer"`, add one line right after the block naming them, e.g. "~4 min per draft and $30/hour are your numbers; the table says Estimate because the pricing service can't tell whose number it is." Name only values `sources` marks as the developer's; never call your own estimate theirs.
3. **"What would you like to do next?"**: numbered choices in a fixed order - **Check costs** (only while AWS costs are estimated), **Change something**, **Compare similar apps' pricing** (only while comparable pricing is not opted in), **Show how this was calculated**, **Set up these plans** - with one starred, then "Nothing is created until you choose **Set up these plans**. Cost tracking, seller registration, and publishing are separate decisions." and the disclosure paragraph. While AWS costs are estimated, **Check costs** is the starred choice and the economics callout explains it; do not add a second cost-check offer. The full workings (every pricing model compared and how the price was calculated, full plan economics, how overage is priced and the gates, the value arithmetic, how the simulated customers were built, every alternative and its quality, cost at low / expected / high scale, the verdict, the confidence evidence and the model defaults with their setting names) print only when the developer chooses **Show how this was calculated**.

The default recommendation is generated by `GetPlanRecommendation`; do not replace or append to it with a hand-written pricing table. The verdict and cost-to-serve lines are part of the recommendation block and are always rendered, including `COST_NOT_CHECKED`, where the engine states the status and does not re-offer the cost check. The control plane also supports first-class tier-priced metrics (a quota's `tiered` arm); it refuses tiered overage (`APPLY_TIERED_OVERAGE`). The recommendation does not emit tier-priced metrics; when a developer explicitly requests one, explain it separately, record the preference, and author it using the current AppQuotaConfig shape in Phase 5. Keep `COST_NOT_CHECKED`, `COST_ONLY`, `THIN_MARGIN`, and `NOT_MONETIZABLE` exactly as rendered.

**Prices in your own words are copied exactly.** The block prints every price to the cent; any line you add around it, and any later reply that names a price, MUST copy that price character for character from the summary or `plans[]` ("Pro at $4.49/month", never "~$4.5" or "about $4.50"). Never round a price or put "~" on it. The "~" in the block belongs to estimates (modeled profit, cost to serve, value), not to prices.

### Answering the developer's questions

When the developer asks why a number is what it is, what a line means, whether something can change, or what would happen if, answer it this way. Asking a question is not approval.

1. **Answer first, in plain words.** Two to five short sentences for a developer with no pricing background, then one line on what they can do: the input to change, a what-if, or that there is no input and the workaround.
2. **Answer from this recommendation.** Find the line in the printed block or in `details` (`.monetize/recommendation.json`) that answers it and quote it. Quote the section that answers; print the whole details only when the developer asks for the full workings.
3. **Never invent a mechanism or a number.** If neither the output nor this skill explains something, say what the output shows and that it doesn't say why.
4. **Run the engine for a what-if.** "What if", "would X change", "what about $Y" are what-ifs or edits (Handling Edits, What-If Mode): run them and quote the engine's line. A "why" question usually needs no run. Never work out a profit, margin, paying share or allowance yourself.
5. **Use plain words**, no model terms.

Never say the simulated customers are the developer's users or anyone's real data, that modeled profit is a forecast, that the same inputs give a different answer on a second run, or that anything in the recommendation is a requirement. Customers in the model choose a plan by what it is worth to them against its price and their alternatives, never by what they cost the developer to serve.

**When there is no input for it.** There is no input for: the Free, Pro or Max allowance; an overage rate or a limit on extra use; the annual discount; a team or per-seat plan; the number or makeup of the simulated customers; the share who never pay; how differently people value a use or judge competitors; App Monetization fees. Say so in one line, keep the engine's plans, and say what the developer can do: change the draft plans before publishing (the modeled numbers then no longer describe them), or change an input that does exist (Handling Edits). Typical usage is an input: changing it resizes every plan.

**"Is this margin take-home?" / "Why is my cheap plan priced higher?"** Margins and profit are after App Monetization fees, but not chargebacks, failed payments or support. The per-payment fee is a big share of a low monthly price, so cheap plans are priced up to cover it, and the annual plan (one payment a year) looks better. Never quote a fee rate.

**"Why charge more than a cheaper competitor?"** When the recommendation uses comparables and the developer asks why the price is above a cheaper competitor's, explain it in plain words:

- Every customer in the simulation looks at every competitor before deciding.
- Not everyone values the same things. Customers who think this app is clearly better will pay more for it. Customers who think the cheaper app is about as good will choose that one.
- The developer loses some customers to the cheaper app, but the ones who stay pay more, and that earns more overall.

For example: "Every simulated customer compares your app with ExampleChef. Some people think yours is clearly better for what they need, and they'll pay more for it. Others think ExampleChef is close enough and pick the cheaper one. Charging $4.49/month means you lose some of those price-focused buyers, but you earn more from everyone else." Copy the price from the summary, as above. Do not say that buyers don't compare or don't notice the cheaper app; the engine has every customer weigh every competitor. No model terms.

End with one neutral line that offers the lower price, for example: "If you'd rather price at or below ExampleChef, you can. Choose **Change something** and I'll show what that price earns."

**"Why not cheaper?" when Pro is already below every competitor.** Say that first: at the typical use, Pro already costs less than every app in the "Similar apps' pricing" table. Then quote whichever of these lines the output has (each is printed only in some cases; never point to one that is not there): the "[competitor] scores higher than your app and costs $X/month, so Pro is priced no higher" bullet in the summary, which is the reason when it is present; the row just below the recommended price in "Modeled profit at nearby prices" (details §1, printed only when the request carried a customer value, i.e. minutes saved, money saved or a value per use; a cost-only or pay-per-use-only output has no such table), which shows what a lower price earns; and the "Priced to match ..." line in details §5, an optional what-if at the main paid competitor's price, so it is higher than Pro here (it is left out when that price is within $0.50 of Pro). With none of them, quote the "Why this recommendation" bullet that names what set Pro's price, or say the output does not give a reason for this price, and offer the what-if; do not claim it earns the most. End with: "If you'd like to try a lower price, say 'what if Pro is $X?' and I'll show what it earns."

**"Why does Pro have a limit when [competitor] has none?"** Answer from the rule in Phase 3 §3 ("Pro's allowance"): Pro is unlimited only for Consumer buyers, and only when even a heavy user costs little to serve; otherwise Pro gets a wider allowance at the same price. Never give the rule's numbers; quote the "Why this recommendation" line that says where Pro's allowance stops, when there is one, and the heavy user's cost on the "Max:" line in details §2 when it is printed. Then offer both directions and let the developer pick: a Max plan for heavy users next to Pro ("add max", `max_tier: true` and `sources.max_tier: "developer"`; re-run; Max is unlimited unless its heaviest buyers would cost more than it charges), a larger or unlimited Pro set on the draft Pro plan before publishing (there is no input for Pro's allowance, so the modeled numbers then no longer describe it), or keeping the limit. If typical usage is wrong, correcting it resizes every plan.

### Assumptions (the table under the price is the correction point)

The developer-owned questions — segment, comparables yes/no, a target gross margin, non-AWS costs — were asked once, in a single message, before the engine ran (Phase 3 Section 1.0). Market size is deliberately not one of them: it is proposed and labelled as a guess, because developers rarely know it. The segment question, in these words or close to them: *• Customer segment: who is this app for — Consumer (individuals paying for themselves, for personal use), Prosumer (individuals paying for their own work: freelancers, creators, indie developers) or Enterprise (a company buying for its people)?* — all three offered, none pre-selected; you may add which one the code suggests, labelled as a hint. Everything else was proposed from the code and the segment defaults. The assumptions table under the recommendation shows both kinds side by side, each labelled with its source in plain words ("Your answer", "From code", "Estimate", "Rule"), so the developer can see what the price rests on and change any line. `segmentConfirmed` is true when the segment row came from the developer's answer and false while it is the code hint.

If a developer **explicitly asks** to see the assumptions before any number ("show me what you're assuming first"), list the inputs you proposed in `inputs.json` in plain words, each with its source, and no price (the API has no assumptions-only output, so nothing is called yet); apply their edits and continue to the run. Do not do this unprompted.

### Existing billing: say it with the recommendation, decide it at setup

When Phase 1 recorded `existingBilling` (Stripe, Paddle, an app-store subscription, a home-grown plan or credits table), the recommendation block is followed by the one agent-written line Phase 3 §1.4 describes: the vendor, what it gates, and the three ways forward (**replace**, **side by side**, **plans only**). Nothing is asked here. The developer's answer is collected in Phase 5 §3 as a hard stop before `configure_plans.py`, and until it is recorded Phase 6 leaves enforcement off: a second gate on a route that is already gated blocks paying customers twice, and metering both systems can charge them twice. If the developer answers in this review anyway, record it and carry it to Phase 5.

### Third-party costs: collect once, confirm at review

Use `thirdPartyCostInputs` to choose the next step:

- **App not hosted on AWS** (Phase 1 found GCP, Azure, Fly or self-hosted infrastructure): the cost check prices AWS services only, so do not recommend **Check costs** as the way to firm up costs, even though the printed block stars it. Say the costs are estimates and ask for the developer's monthly hosting and per-use costs instead (same formats as below). The engine's cost line still reads "estimated AWS rates"; tell the developer that label means "estimated", not AWS.
- **Asked up front (Phase 3 Section 1.0, question 4):** the normal case. The developer named amounts, said `none`, or left some unknown before the engine ran; the "Costs" row of the inputs table shows what was used ("non-AWS: ..."). If anything is still unknown, say so in one line after the printed block: "If you choose **Check costs**, I'll pin down the third-party amounts during it. Otherwise, give me the missing ones now — a flat USD/month such as `Convex = 25`, or a per-unit rate on an action such as `Anthropic API = 0.012 per generate_report`. Use `0` for a free vendor, `skip` to exclude one from this estimate."
- **Not yet collected (the question was skipped or the run entered mid-pipeline):** include the collection invitation in one line after the printed block, naming any detected vendors: "...or if you skip the check, tell me your non-AWS costs now — ... or `none` if you have no third-party costs." Do not display an empty "confirm these costs" list.
- **The developer opts into Phase 2:** let §2b collect the vendor labels and monthly amounts there, then present those answers when the cost-calibrated recommendation returns for review. If they already supplied answers, reuse them.
- **Inputs were already collected (`collected: true`):** show the amounts, per-unit rates with their actions, unknowns, and skip/remove decisions followed by "Confirm these costs or tell me what to change." For an explicit "none," show "No third-party costs declared." Do not repeat the full collection prompt.
- **Phase 2 is skipped:** use the answers supplied in review and ask only about missing or changed inputs before final approval. Apply Phase 2 §2b's vendor/amount collection rules, including its SDK-only stored-cost read when appId and credentials are already available; this does **not** run the optional AWS cost check. No AWS credentials are needed to supply these inputs. Explicit `0`, `none`, unknown amounts, and `skip` are valid responses; a missing answer is not `none`.

Explain that confirmed amounts will be saved in Phase 5 for ongoing recommendations. If a skipped vendor has a stored cost, disclose that it remains part of the app's saved costs unless the developer explicitly requests removal.

After an amount changes, update `fixed_monthly_cost` or the action's `unit_cost` in `inputs.json` (sums with `python3`) and re-call `GetPlanRecommendation`; the engine recomputes the margins and break-even, and you show the delta (Handling Edits). If Phase 2 never ran, retain the vendor subtotal for Phase 5 and keep `cost_complete: false`: unavailable AWS costs stay unknown, and collecting vendor costs does not authorize an AWS cost check or make the cost estimate complete.

**Do not ask about infrastructure cost tracking here.** It grants AWS App Monetization cross-account read of the account's cost data, which is a permission, not a pricing choice; Phase 5 explains it and asks for its own yes immediately before enabling it.

The block already ends with these choices and "Nothing is created until you choose **Set up these plans**."; do not add a closing question of your own. The price is the developer's to set; the skill only suggests.

---

## Handling Edits

If the developer requests changes:

| Request | Action |
|---------|--------|
| "Change Pro to $29/month" | The price is the developer's call. Run it as a what-if first (`plan_prices: {"Pro": 29}`) and print the engine's "At $29.00, Pro ..." line, so they see its profit, paying share and verdict; never work the numbers out yourself. If they keep it, replace the `plan_prices` entry with `kept_prices: {"Pro": 29}` in inputs.json and re-call `GetPlanRecommendation`: `plans.spec.json` is written from the plans rebuilt at $29 (Pro's overage, the Annual plan and the credit packs follow it; Max may be re-priced or left out, and the what-if line says which). Print the line verbatim; Phase 5 uses the spec as written. Never edit a price in `plans.spec.json` by hand |
| "Charge $29 per headshot set" (pay as you go) / "keep Max at $49" | Same as "Change Pro": a what-if first, then `kept_prices` with the engine plan name or the developer's name for it from `plan_names`: `{"Pay as you go": {"<action name>": 29}}` for one action's rate (one action per call; one rate for every action, `{"Pay as you go": 0.25}`, only on a pooled per-use recommendation), `{"Max": 49}` for Max (it must stay above Pro; keep both with `{"Pro": 29, "Max": 49}`). Re-call, print the what-if line, and say any ⚠️ it prints (a rate below what one use costs, a Max below what its heaviest user costs) in your own words once. The developer may keep a below-cost price; it is their call |
| "Give free tier 50 reports" | The engine sizes the Free quota by its own rule (from typical use, how much the lightest simulated users use, and what free users cost), not from competitors' free plans, and the request has no input for a different one. Say so, keep the engine's quota in the plans you set up, and tell them they can change it on the draft Free plan before they publish (Phase 5 creates drafts only); the cost-to-serve line reflects the engine's quota |
| "Add a Team plan" / "price per seat" / "teams are ~20 people" | There is no Team or per-seat plan: say so, and that every price is per user (for Enterprise too). Do not set `team_size` (the API rejects it) |
| "Add a Max plan" / "no Max plan" | Set `max_tier: true` / `false` and `sources.max_tier: "developer"`; re-run. Pro's price and overage rate can move (Pro is priced again with or without Max next to it), and the Annual plan moves with Pro; show the before → after. Asking for Max on an unlimited Pro gives Pro an allowance and overage again (Phase 3 §3, "Pro's allowance"); say so |
| "No free tier" / "add a free tier" | Set `free_tier: false` / `true` and `sources.free_tier: "developer"`; re-run |
| "Make export Pro-only" | Plans have no capabilities: each plan includes a quota of every billable action, and the request has no input that leaves one out of Free. Say so, keep the engine's Free quota in the plans you set up, and tell them they can set that action's Free quota to 0 (blocked) on the draft Free plan before they publish |
| "Show a 70% margin" | Add `0.7` to `margins`; re-run. The reference line changes; the overage rate changes only if 70% becomes the lowest margin named (for example, the only one) and cost at 70% exceeds the included price per unit. With a value estimate the engine does not price to the margin, but when 70% becomes the lowest margin named it also limits how far Pro's allowance is widened, and the new overage rate and allowance can move the recommended price: show the before and after. With no value estimate, no usable comparables and no price in mind, the price is cost to serve at the lowest margin named, so it moves when 70% becomes the lowest. |
| "No annual plan" | Set `annual_opt_in: false` and `sources.annual_opt_in: "developer"`; re-run (the monthly plans do not change) |
| "Add an annual option" | Set `annual_opt_in: true` and `sources.annual_opt_in: "developer"`; re-run and re-present. The engine builds the Annual plan (off twelve months by the buyer type's discount, or less when that year would not cover its cost to serve; with no pricing-model preference it keeps to subscriptions, and the summary names the pay-per-use option it would otherwise have been) or, with a pay-per-use preference, says why there is none. Print its lines; never price the annual plan by hand. Phase 5 maps it to `ANNUAL` as a second plan. |
| "Make it annual-only" | There is no annual-only option: the Annual plan sits next to the monthly plans (a monthly buyer can upgrade to it at any time, prorated). Say so, and offer to keep both or drop the Annual plan (`annual_opt_in: false`, `sources.annual_opt_in: "developer"`). |
| "Make the annual discount 25%" / "no discount on annual" | The request has no input for the annual discount (Phase 3 §2d). Say so, keep the engine's Annual plan or drop it (`annual_opt_in: false`, `sources.annual_opt_in: "developer"`), and tell them they can change its price on the draft plan before they publish. Don't price it by hand. |
| "It's for Enterprise" / "Prosumer, not Consumer" / "Consumer, not Enterprise" | Set `segment` and `segment_confirmed: true` in inputs.json (and `segmentConfirmed: true` in the output model); re-call `GetPlanRecommendation`; show before → after. With comparables, re-check the feature weights for the new segment (`competitive-intelligence.md` step 5d); if they change, record "developer: segment is now {segment}" as `yardstick.change_reason`. |
| A customer-type row is off ("teams are 50% of users", "each review is worth less to teams") | Edit that type in `customer_segments` (share, uses per month, value per use, how similar); re-call `GetPlanRecommendation`; show before → after |
| "Each draft saves 20 minutes, not 10" / "our users earn $100/hour" / "nobody would pay half their time for this" | Set the action's `minutes_saved` (and range), `hourly_rate` or `value_share`, and mark it `"developer"` in `sources` (e.g. `"actions[0].minutes_saved": "developer"`); re-call `GetPlanRecommendation`, then add the "your numbers" line after the block (Presentation Format, item 2). With comparables in the choice the engine uses its own share, so `value_share` moves only the "your app's value alone" cross-check and the confidence comparison, not the recommended price: say so before changing it |
| "People use it to relax, not to save time" / "it's a game" | Set `value_kind` to `experiential` and remove `minutes_saved`, `money_saved`, `prv`, `hourly_rate` and `value_share`; re-call `GetPlanRecommendation` |
| "It saves people time after all" | Set `value_kind` to `productivity` and propose `minutes_saved`, `hourly_rate` and `value_share` (Phase 3 §1.1a); re-call `GetPlanRecommendation` |
| Experiential, comparables declined: "I have a price in mind: $X" | Set `published_price: X` in dollars ($2.99 is `2.99`, not `299`); re-call `GetPlanRecommendation`. The API prices at $X, raised to cost to serve at the lowest margin named when $X is below it, and says so; show before -> after. |
| Experiential: "Use comparables after all" | Set `comparables_opt_in: true`, run stage 3.2b (Phase 3 §1.2) and re-call `GetPlanRecommendation`. Comparables then set the price and `published_price` is shown for comparison only. |
| An alternative is wrong ("SampleNotes is much better than us", "nobody does this by hand") | For what customers do by hand: change that `outside_options` entry's effort or quality, or remove it. For a comparable app: correct its price, what it includes, its overage, how it charges or its link, or remove it from `comparables`; a "much better / worse than us" remark changes its feature scores (`features`), and say which score you changed. Make the same change to that candidate in `.monetize/comparables.json` (adding a competitor means a full candidate entry there, steps 3-7 of `competitive-intelligence.md`; removing one removes it there too) and re-run the step 6 checks it affects, or `recommend.py` sends nothing. Re-call `GetPlanRecommendation` |
| The developer disputes how a competitor or this app compares on a feature ("we're better at privacy than that", "nobody here picks on speed") | A competitor's score: change it in `comparables` and in its `comparables.json` candidate. This app's score or a weight: change `features.ours` / `features.weights` and the same `yardstick` fields in `comparables.json`, and write the correction as `yardstick.change_reason` ("developer: privacy is end-to-end encrypted, 1.0"), or `recommend.py` sends nothing. Re-run the step 6 checks it affects and re-call `GetPlanRecommendation`; show before → after. |
| "Research the competitors again" / "check the competitor prices again" / "redo it from scratch" | Follow `competitive-intelligence.md` step 11: start from the saved `comparables.json`, refresh prices and tiers, add any competitor you find scored on the same features and weights, and change the features, weights or this app's scores only for new evidence (recorded in `yardstick.change_reason`). Re-call `GetPlanRecommendation`; print the "What changed since the last recommendation" list and say which change moved the price. Nothing changed means the same price. |
| "What if Pro is $7.99?" | Set `plan_prices: {"Pro": 7.99}` in inputs.json (with `plan_names`, the developer's plan name works too: "What if Home Cook is $7.99?" is `{"Home Cook": 7.99}`) (`Max` or `Pay as you go` work the same way when the recommendation has that plan; whole cents, and at least $0.01 per use); re-call `GetPlanRecommendation`. The recommended price does not move: print the engine's "At $7.99, Pro earns ..." line verbatim and show the delta against the recommended price in profit, paid share and verdict (Phase 3 §4). |
| "Make it flat" / "per use instead" | Set `pricing_model_pref` and `sources.pricing_model_pref: "developer"` in inputs.json; re-run; show the delta in price, paid share, profit and verdict. A "per use" request can come back as pay per use with a rate per action (`PER_USE_SPLIT`, `preferenceOutcome: NOT_HONORED`) when the actions' values or costs are far apart: print the engine's reason line and show the rate per action (Phase 3 §2c). |
| "One rate for everything" (after a rate per action) | There is no input that forces one rate when the actions' values or costs are far apart: one rate would charge the cheaper action more than it is worth or sell the expensive one near cost. Say so in one line and offer what makes one rate fit: bill the cheaper action in a larger unit (e.g. per 10 receipts), or stop billing an action that is worth almost nothing; re-run after the change. |
| "Price it the way similar apps do" (after the plan-model line) | That is a stated model preference: set `pricing_model_pref` (and `sources.pricing_model_pref: "developer"`) to the token in `comparables.json` → `summary.plan_models.model_pref` (`"TIERED"`, `"FLAT"` or `"PER_USE"`; never the `engine_option` display label) and re-call `GetPlanRecommendation`; show before -> after (pricing model, price, paying share, modeled profit). If `model_pref` is `null` (`engine_option` is `mixed` or none), do not set `pricing_model_pref`: say there is no common model to price and ask which model they want. |
| "Yes, use comparable apps" / "ignore comparables" | Flip `comparables_opt_in`; on yes run stage 3.2b (Phase 3 §1.2) and re-run (the recommendation's "Similar apps' pricing" section lists them with links). |
| "It's a one-time purchase" | Set `credit_pack: true` (one-time payments are credit packs sold alongside the plans; the engine rejects `one_time`); re-run and map the pack in Phase 5. |
| "What if Pro is $12?" | Same as "What if Pro is $7.99?" with `plan_prices: {"Pro": 12}`; re-state the viability verdict if it changes. |
| "Call Chef 'Head Chef'" / "standard names" | Edit `plan_names` (Phase 3 §2e) or set it to null, rebuild the spec (`recommend.py --spec .monetize/recommendation.json .monetize/inputs.json > .monetize/plans.spec.json`) and reprint the recommendation in the new names (`recommend.py --show .monetize/recommendation.json .monetize/inputs.json`). No API call; prices do not change. From then on use only the new names |
| Supplies or changes a third-party cost ("Convex = 25", "Anthropic API = 0.012 per generate_report") | Update `thirdPartyCostInputs`; a fixed change moves `fixed_monthly_cost` and a per-unit change moves that action's `unit_cost` in `inputs.json` (sums with `python3`). Re-call `GetPlanRecommendation`, which recomputes the overage rate, margins and break-even, and show the delta. A cost in another currency: convert it to USD and say so, with the rate and its source (SKILL.md → Pricing guardrails). Persisted after approval in Phase 5 §6b (SDK path). |
| "Remove the Stripe cost" | Preserve the identified vendor in `thirdPartyCostInputs` with `decision: "remove"`, take it out of `fixed_monthly_cost` or the action's `unit_cost` in `inputs.json`, and re-call `GetPlanRecommendation`. On the SDK path this authorizes `DeleteThirdPartyCost` in Phase 5 §6b after approval (mere absence never deletes). |

After each edit, re-call the API with every unrelated input unchanged and show **only what moved**, then ask whether to keep or revert the change:

```text
Changed: Pro price $15.99 → $12.00

| Result | Before | After |
|---|---:|---:|
| Paying share | 4.0% | 5.2% |
| Monthly profit | $16,000 | $13,400 |
| Cost to serve | $1.30 | $1.34 |
| Verdict | HEALTHY | HEALTHY |

Keep this change or revert? Keeping it does not change any existing plan.
```

The numbers above are an illustration; take every value from the before and after API results. Include a row only for a result that changed or that the developer asked about, and say in one line why any dependent value moved (for example "cost to serve rose because more customers now pay"). The same delta table applies to the pricing model, tier inclusion, quotas, overage rates, costs, value, customer type, the DIY assumption and comparables. Reprint the full recommendation only when the final plan structure changes (a plan added or removed, or a different pricing model).

**On revert, re-call.** Restore the previous `inputs.json` and call the API again. Every call rewrites `.monetize/recommendation.json` and `.monetize/plans.spec.json`, so until it runs again they still hold the change the developer reverted, and Phase 5 would set up those plans.

**A scoped edit must change ONLY what the edit touches — carry every unrelated figure forward verbatim; do NOT re-estimate from scratch.** When the developer corrects or adds one thing (e.g. "you forgot compute cost"), recompute only the affected line and the totals that depend on it. **Every other previously-stated number must stay identical** — reuse the value from the prior output, don't re-derive it. Re-running a fresh estimate silently drifts unrelated figures (e.g. an S3 line wandering $0.02 → $0.50 with no reason), which reads as sloppiness and destroys trust in the whole estimate. If a value genuinely *must* move as a consequence of the edit, say so explicitly and show why (`S3: $0.02 → $0.04 because included quota doubled`); any movement you can't justify is a bug, not a re-estimate. When in doubt, treat prior figures as fixed inputs and touch only the delta.

---

## What-If Mode

When the developer asks "what if X?", the engine answers; you never recompute margins, projections or break-even yourself:

1. A named price → `plan_prices` (Phase 3 §4); any other change → edit `inputs.json` (every call rewrites `recommendation.json` and `plans.spec.json` from the inputs it was given). A price the developer keeps afterwards → `kept_prices` (Handling Edits above).
2. Re-call `GetPlanRecommendation` (Phase 3 §1.3; fail closed if it is unavailable).
3. Show the **delta table** from the engine's output (Handling Edits above): only the affected results, before and after.
4. Ask: "Keep this change or revert? Keeping it does not change any existing plan." On revert, restore the previous `inputs.json` and re-call, so the saved recommendation and plan spec match the inputs the developer kept.

Keep it fast — no need to re-run Phase 1 or 2. Choosing **Set up these plans** twice is harmless: Phase 5's preflight reads live state first, so a second run adopts what the first created (idempotent) instead of duplicating it.

---

## Guardrails

Note (but don't block, and don't steer toward a higher price) if:

- A paid plan's price is **below its own cost** — state it as a fact (a loss-leader may be intended); don't tell them to raise it. A merely *low* margin is not flagged — a low or zero margin is the developer's valid choice.
- Free tier gives away > 50% of Pro's quota — a cost-center fact, not a verdict.
- More than 5 plans defined (API limit) — a real hard limit, so this one does block.
- **Inverted price ladder** — a tier priced higher than any tier above it in the tier ladder (e.g. an entry "Starter" at $100,000/mo sitting below a "Pro" at $39/mo). Price MUST be non-decreasing as the tier ladder rises (cheapest → priciest); a lower tier priced above a higher one is almost always an error or a misread instruction — surface it and confirm before persisting. This is especially likely after a **single-tier price edit** (see Phase 3 Section 4): changing one tier's price without checking its neighbors is how the ladder inverts.

---

## On Approval

Once the developer has explicitly approved, proceed to Phase 5: Configure. The approval covers the pricing configuration only (see CRITICAL CONSTRAINT).

When you confirm what was approved or list the plans that will be set up, read each plan's price and overage price from `.monetize/plans.spec.json`, not from memory or an earlier message, and write them exactly as the file has them (a `subscriptionPrice` with `amount` `"4.49"` is "$4.49"; one-time pack prices are in `oneTimePrices`).

Phase 5 owns the write-time prerequisites — resolving AWS credentials, establishing the appId (creating the app only when the developer doesn't already have one), and checking the AWS CLI (Phase 5 step 1b) — so don't re-collect them here. See `references/phase-5-configure.md` §1.

---

## Output Model

Pass the updated `PricingRecommendationOutput` to Phase 5, including `thirdPartyCostInputs`. Phase 5 consumes the approved input list even when no `CostEstimationOutput` exists.

The following shared shape is carried by the Phase 2 and Phase 3 output models. It is local conversation state, not an API request:

```typescript
interface ThirdPartyCostInputs {
  collected: boolean;  // true after the developer responds; explicit "none" = true with items: []
  items: {
    label: string;                    // developer's chosen label
    costType: "fixed" | "variable";   // fixed = flat monthly; variable = per-unit rate on one billable action (Phase 2 §2b)
    monthlyAmount: string | null;     // decimal USD/month, 2dp; required for include, null if unknown.
                                      // fixed: the amount itself; variable: unitPrice × assumed use × EXPECTED paying users,
                                      // what Phase 5 persists as the API's `amount` (frequency MONTHLY, a monthly figure only)
    unitPrice?: string;               // variable only — decimal USD per unit, as given
    unit?: string;                    // variable only — "request" | "input_token" | "output_token" | "message" | ...
    actionName?: string;              // variable only — the BillableAction that incurs it
    decision: "include" | "unknown" | "skip" | "remove";
    description?: string;             // what Phase 5 saves as `description`: a variable cost's rate and action, a converted cost's original amount and rate
    costId?: string;                  // existing stored row, retained across a rename or removal
  }[];
}
```

Keep unknown/skip/remove entries in this list so their meaning survives the handoff; only `include` entries contribute to the estimate — fixed ones to `fixedMonthlyCost`, variable ones to their action's `unit_cost`. A detected vendor or stored read alone does not set `collected`. A removal decision requires an explicit developer request; an empty list or skipped estimate never implies deletion.
