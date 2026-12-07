---
_fragment: collect
_of_phase: feedback
_contributes:
  - trace.json (anonymized migration trace)
  - feedback.json (survey state, trace_included flag)
---

# Feedback — Collect

> **Fragment unit.** See `feedback.md` for how it is composed into the sidebar.

Intended to ask five optional questions and build the anonymized trace. **Neither exists
yet: this fragment defines no question set and no trace builder.** Until it does, load it
only to say so. Tell the user the feedback step is not available for `azure-to-aws` yet,
ask nothing, and write neither `feedback.json` nor `trace.json`. Do not improvise
questions and do not assemble a trace by hand: an improvised trace is the way an `azure_id`
or subscription ID ends up in it. The sidebar's completion gate requires neither file
while this fragment is wiring only, so the sidebar completes without the artifacts.

**The anonymization rule is a hard boundary, not a best effort.** `trace.json` carries
phase timings, counts, size bands, and which routes fired. It never carries resource
names, ARM resource IDs, subscription or tenant IDs, file paths, or exact dollar
figures. Azure raises the stakes here relative to the sibling skills, because an ARM
resource ID embeds the subscription ID and the resource group name in a single string
— a trace that copies an `azure_id` verbatim leaks both.

## Status — skeleton (build step 1)

Wiring only; the question set and the trace builder land alongside the fixtures work. `render-to-aws`'s `feedback-collect.md` is the implemented sibling to compare when this is written.
