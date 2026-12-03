---
_fragment: startup-programs
_of_phase: generate
_contributes:
  - STARTUP_PROGRAMS.md
---

# Generate — Startup Programs

> **Fragment unit.** See `generate.md` for how it is composed into the phase. It runs in the file-only `rw` worker.

Write `$MIGRATION_DIR/STARTUP_PROGRAMS.md` when `preferences.json` has `ai_constraints.ai_monthly_spend.value` or `startup_constraints.startup_program_status.value`. bedrock-migration-assessment asks both questions (its Clarify Q3 and Q11) and the AI handoff merges the answers into `preferences.json`, so a run with no AI track, a deferred one, or the `traditional_ml` route has neither and skips this fragment. The file summarizes the AWS startup programs that apply, based on `startup_constraints.startup_program_status.value` and the workload type, **not** on Azure or AI spend bands alone.

**Content rules (all amounts from AWS official sources only):**

```markdown
# AWS Startup Programs for Your Migration

Based on your migration profile, here are the AWS programs most relevant to you.
Credits apply to Bedrock usage (Claude, Llama, Nova, and other third-party models).

## AWS Activate Credits

AWS Activate provides promotional credits to offset AWS costs including Amazon Bedrock.
Apply at: https://aws.amazon.com/startups/credits/

### Which tier applies to you

| Your situation                          | Package                     | Credits        | How to apply                                                           |
| --------------------------------------- | --------------------------- | -------------- | ---------------------------------------------------------------------- |
| Self-funded, no VC/accelerator          | Activate Founders           | Up to $5,000   | Apply directly at aws.amazon.com/startups/credits — no Org ID needed   |
| VC or accelerator-backed (pre-Series B) | Activate Portfolio          | Up to $200,000 | Get your Activate Provider Org ID from your VC/accelerator, then apply |
| Ready to scale post-Activate-Portfolio  | AWS Credits for AI Startups | $200,000+      | Invite-only — talk with your AWS Account Manager                       |

**Activate eligibility (Founders & Portfolio):** Pre-Series B, founded in the last 10 years, AWS Account on Paid Tier Plan, and either new to Activate Credits or requesting more credits than previously received.
Credits expire within 1–2 years. Apply when you're ready to ramp up AWS usage.

[Conditional — only if ai_constraints.ai_monthly_spend.value is "$2K-$10K" or ">$10K" AND agentic_profile.is_agentic == true:]

## AWS Generative AI Accelerator

An adjacent cohort program for agentic AI startups, distinct from the AWS Activate credits-hub funnel above. Highly selective. The 2025 global cohort selected 40 startups; consult the program page for the next cohort cycle.

- **Credits:** Up to $1,000,000 in AWS credits
- **Program:** 8-week cohort with mentorship, technical support, and go-to-market resources
- **Best for:** Startups with production agentic workloads and significant AI spend
- **Apply:** https://aws.amazon.com/startups/generative-ai/accelerator/

[End conditional]

### Your profile

[Conditional block — render exactly one branch from `startup_constraints.startup_program_status.value` inside the generated file:]

- **`eligible_founders`:** **Startup status:** eligible for **Activate Founders** (self-funded / pre-VC, not yet applied). **Recommended action:** Apply for Activate Founders ($5,000) before ramp-up.
- **`eligible_portfolio`:** **Startup status:** likely eligible for **Activate Portfolio** (VC/accelerator-backed, not yet applied). **Recommended action:** Get Activate Provider Org ID from your investor, then apply.
- **`has_credits`:** **Startup status:** AWS Activate credits already on account. **Recommended action:** Confirm credits are active before you deploy anything on AWS.
- **`unknown`:** **Startup status:** not confirmed in Clarify. **Recommended action:** Review both tiers above; self-funded → Founders, VC/accelerator-backed → Portfolio. Do **not** label a single tier as "yours" until confirmed.

- **AI monthly spend:** [from `ai_constraints.ai_monthly_spend.value`]

## How to use credits during this migration

1. Apply for AWS Activate **before** you deploy anything on AWS — credits apply automatically to new charges
2. Credits cover eligible AWS services including Fargate, Aurora, S3, CloudWatch, and Bedrock models (both Amazon first-party and third-party foundation models)
3. **Credits do NOT cover upfront Savings Plans or Reserved Instance fees.** If the Estimate phase recommended Savings Plans for cost optimization, those commitments must be paid separately — credits apply to on-demand usage only.
4. Monitor your balance: AWS Console → Billing → Credits
5. Credits do not apply retroactively — apply before incurring costs

## Next steps

- [ ] Apply for AWS Activate at https://aws.amazon.com/startups/credits/
- [ ] If VC/accelerator-backed: get your Activate Provider Org ID from your investor
- [ ] Apply credits before you deploy anything on AWS
[Conditional — only when the Generative AI Accelerator section above is included:]
- [ ] Apply for AWS Generative AI Accelerator: https://aws.amazon.com/startups/generative-ai/accelerator/
[End conditional]
```

**Generation rules:**

- Always include the Activate decision table (both Founders and Portfolio rows).
- When `startup_constraints.startup_program_status` is absent, render the `unknown` branch, as the report does (`references/shared/report-decision-core.md`).
- When `ai_constraints.ai_monthly_spend` is absent, omit the AI monthly spend line and the Generative AI Accelerator section.
- Only include the Generative AI Accelerator section when `ai_constraints.ai_monthly_spend.value` is `"$2K-$10K"` or `">$10K"` AND `ai-workload-profile.json` has `agentic_profile.is_agentic == true`
- If `startup_constraints.startup_program_status.value == "has_credits"`: replace the "Apply for AWS Activate" steps with "You already have AWS Activate credits — ensure they are applied to your account before you deploy anything on AWS"
- If `startup_constraints.startup_program_status.value == "unknown"`: **never** write `your status: eligible_founders`, `your status: eligible_portfolio`, or "Eligible Founders tier" in this file or the migration report — use neutral copy per the `unknown` branch above
- If `startup_constraints.startup_program_status.value == "eligible_founders"`: may recommend Founders specifically; still mention Portfolio exists for VC-backed teams
- If `startup_constraints.startup_program_status.value == "eligible_portfolio"`: may recommend Portfolio specifically; still mention Founders for self-funded teams
- Do NOT include any credit amounts not sourced from official AWS pages (aws.amazon.com)
- Do NOT reference MAP, IW Migrate, or ISV Workload Migration Program — these are enterprise/partner programs, not startup self-service paths
- Do not run the checker here: the `rw` worker cannot run `python3`, so `generate.md` § Step: Run the phase step 8 runs `validate-startup-program-artifacts.py` in the main window after this fragment returns.

## Status — implemented

Ported from gcp-to-aws `generate-startup-programs.md` when Generate moved its AI track to bedrock-migration-assessment.
