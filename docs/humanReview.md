# Durable human review

With `HUMAN_REVIEW_ENABLED=false` (the default), documents follow the existing
extraction path and produce only silver output. When enabled, each new instance
captures the review settings and the contents of `prompts/review.yaml`. Updating
that file changes new cases; waiting cases retain their original rules.

The model's original result stays in silver. A clean result is released to gold
with its case ID and `released_by=rule` metadata, without creating a review record.
A flagged result waits for a person. An approval can include a corrected JSON
object or list; gold receives that value, while the review record stores the field
differences. Reject, cancel and expiry do not release the document.

Deploy `infra/main.bicep` with `humanReviewEnabled=true` and upload
[`data/review.yaml`](../data/review.yaml) to the prompt container. The infrastructure
creates the `reviews` Cosmos container, partitioned on `/id`. Existing installations
can deploy `infra/modules/db/reviews.bicep` separately, supplying `accountName` and
`databaseName`, then configure these app settings:

| Setting | Default |
| --- | --- |
| `HUMAN_REVIEW_ENABLED` | `false` |
| `COSMOS_DB_REVIEWS_CONTAINER` | `reviews` |
| `REVIEW_CONFIG_FILE` | `review.yaml` |
| `RELEASE_CONTAINER` | `gold` |
| `REVIEW_AUTH_MODE` | `key` |

This version implements function-key authorization. Treat a key holder as an
operator: the caller supplies the audit actor, which is not an independently
verified identity. Do not expose a function key to an untrusted browser client.

The rule file has a `review` mapping. `mode` is `always`, `never` or `rules`.
`when_any` tests dotted field paths, including any object in a list. Supported
operators are `>`, `>=`, `<`, `<=`, `==`, `!=`, `missing`, `in`, `not_in` and
`contains`. Numeric comparisons normalize currency punctuation. Invalid JSON,
unreadable numbers and unavailable or malformed rules require human review.
`timeout_hours`, `operator_wait_hours` and `remind_every_hours` accept positive decimals.
`approvals_required` is one or two; two approvals must come from different actor
names and concern the same corrected content. Key mode does not prove two identities.

The API returns JSON. Supply the function key in `x-functions-key`, never in a URL.
Set `REVIEW_URL` to the app's HTTPS `/api` URL and keep `FUNCTION_KEY` private.

```powershell
$headers = @{ 'x-functions-key' = $env:FUNCTION_KEY }
Invoke-RestMethod -Method Get -Uri "$env:REVIEW_URL/reviews?status=awaiting_review&limit=50" -Headers $headers -TimeoutSec 30
```

Follow `next_cursor` to obtain subsequent pages. Pages have no global sort order:
the [Cosmos Python SDK](https://learn.microsoft.com/python/api/overview/azure/cosmos-readme)
supports resumable cross-partition tokens for streamable queries, not `ORDER BY`.
A case can be read at
`GET /reviews/{id}`; its original model output is included. `GET /reviews/{id}/document`
downloads only the blob recorded for that case, with no SAS URL or arbitrary path
parameter. The current Python response binding buffers the download and rejects
documents larger than 50MB; it is not a streaming response.

After setting `CASE_ID` to a returned case ID:

```powershell
$body = @{ decision = 'approve'; actor = 'demo-reviewer'; comment = 'Checked against the document' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$env:REVIEW_URL/reviews/$env:CASE_ID/decision" -Headers $headers -ContentType 'application/json' -Body $body -TimeoutSec 30
```

Use `decision=reject` to reject. Include `corrected_output` for corrections; invalid
model JSON requires a valid corrected object or list before approval. Accepted
commands return 202 only after the orchestration records them. A repeated decision
returns 409. A 503 acknowledgement timeout means the event was submitted: read the
case before retrying. A command ID is included for reconciliation.

`POST /reviews/{id}/cancel` accepts `actor`, `comment` and `reason`.
`POST /reviews/{id}/retry` accepts `actor` and `comment` and is available only in
`needs_attention`. Both use JSON objects and the same headers as a decision.
The orchestration alone writes records; HTTP endpoints only deliver Durable events.
The gate accepts both object payloads from REST and JSON-string payloads from the
Python Durable client, retaining the actor and command ID in either form.

Each business activity gets five automatic attempts, with a five-second retry
interval. This Python Durable SDK does not expose a backoff coefficient. After
exhaustion, the case records the failed step and waits for retry, cancel or the
operator deadline. Retry repeats only that step, preserving earlier activity
results. The release activity never creates a missing container. Its stable blob
path and overwrite semantics make a repeated release idempotent.

Cancel is durable and prevents subsequent steps. It cannot undo an activity already
running: the orchestration waits for that activity to settle before ending. The
review helpers also work in other orchestrations; the unit suite runs them from a
small workflow with no document-pipeline imports. Every wait has a durable timer;
the flow cancels unused timers and reuses one cancellation event task.

Do not change orchestration logic under waiting instances without a versioning or
drain plan. A host restart is supported because activity results, snapshots and
events are durable; deploying incompatible orchestrator code is a different action.

Evaluation inputs under `_eval/` bypass review and release. See
[evaluation.md](evaluation.md) for the isolated golden evaluation procedure.
