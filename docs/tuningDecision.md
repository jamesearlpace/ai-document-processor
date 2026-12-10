# Tune a system prompt

`scripts/tunePrompt.py` evaluates proposed system prompts through the deployed
pipeline. It is an explicit developer command, never a deployment hook. A successful
run writes a local proposal for a person to review; it never publishes that proposal.

Use the environment and dependencies in [evaluation.md](evaluation.md). The CLI
identity also needs access to read the deployed model settings (including App
Configuration Data Reader when values are in App Configuration) and Cognitive
Services OpenAI User on that model account. The model deployment, endpoint and API
version come from the live app/configuration. There is no model override. Under
network isolation, run from a machine with access to Storage, App Configuration
and the model endpoint, such as the private VM.

```sh
python scripts/tunePrompt.py --report eval-reports/tune.json
```

The command reads the live `PROMPT_FILE` blob. For an intentionally weakened
starting point, make a local copy of that YAML and edit only `system_prompt`, then:

```sh
python scripts/tunePrompt.py --prompt eval-reports/weakened.yaml --report eval-reports/tune-weakened.json
```

Changes to the user prompt, response schema or other YAML settings are refused.
`--transport cli` selects the existing CLI blob transport; model revisions still
use the OpenAI SDK with the checked Azure CLI identity. The default is `sdk`.
No authentication flow or account switch is performed by tune.

The golden set must contain at least 20 document/expected-answer pairs. The split
orders filenames by SHA-256 and reserves `holdout_percent` (default 30 percent,
rounded up, with a minimum of six documents). The same filenames produce the same
split regardless of directory iteration order. Freeze the set during a comparison;
adding or renaming files can change membership.

The command prints a maximum call estimate before service work. This includes a
baseline evaluation of both splits, up to `max_rounds` tune evaluations and one
final holdout evaluation, plus one model revision call per round. For the shipped
37 documents, the default split is 25 tune / 12 holdout: at most 124 document
evaluations and three revision calls. Each document ordinarily incurs Document
Intelligence and extraction-model calls; retries, pages, multimodal extraction
and token usage can increase charges. This is a call estimate, not a currency quote.

Only failed tune fields, their expected/actual values and the current prompt are
sent to the revision model. The holdout results never enter that loop. A revision
is kept only if its tune score improves; at most three are attempted. The best
candidate is then evaluated once on holdout. It must beat the holdout baseline by
`min_gain` (default 0.02) and introduce no extra wrong value for any field on either
split. These settings come from the `tune` section of the golden set's `eval.yaml`.
The scorer and thresholds are not changed. A tune-only gain is explicitly reported
as overfit and rejected. An already-correct tune split needs no revision.

The JSON report contains the before/after system prompts, separate baseline and
candidate tune/holdout scores, per-field changes, round decisions, live build/model,
evaluation run IDs, cost estimate and live prompt ETags before/after. A concurrent
configuration or live-prompt change aborts the proposal. Service failure, incomplete
evaluation or cleanup failure also aborts it. Evaluation uploads are confined to
`_eval/<run-id>/`, skip human review and release, and use the existing cleanup.

On acceptance, the default proposal is `data/prompts.proposed.yaml`; customize it
with `--proposal`. Existing proposals are never overwritten. Review or move an
earlier proposal before another run. A declined run writes only its report. Exit 0
means a completed proposal or explained decline; exit 2 means refusal or an error.
Read the report's `status` rather than treating exit 0 as an accuracy claim.

A person reads the prompt and report, copies an accepted proposal into
`data/prompts.yaml`, commits it and deploys. Deployment evaluation measures it again.
Keep private examples and reports out of public Git. The small synthetic golden
set and non-deterministic model limit what the score can establish. Local tests
prove the control logic; a live weakened/good prompt exercise and unchanged live
ETag are still required to establish cloud behavior.
