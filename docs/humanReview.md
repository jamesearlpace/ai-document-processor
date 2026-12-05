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

In key mode, treat a key holder as an operator: the caller supplies the audit
actor, which is not an independently verified identity. Do not expose a function
key to an untrusted browser client. Entra mode uses the platform identity instead.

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

## Entra identity and roles

The app uses [App Service Authentication](https://learn.microsoft.com/azure/app-service/overview-authentication-authorization)
to validate tokens and browser sessions. The platform allows anonymous requests
through so Event Grid can still reach its key-protected webhook. Each review
route then requires the platform's signed-in principal. Never enable
`REVIEW_AUTH_MODE=entra` on a host without the matching platform authentication
configuration. Never use a local reverse proxy that trusts caller-supplied
identity headers.

Create the application with an administrator in the intended tenant. Supply the
existing subscription and azd environment explicitly; the script refuses a CLI
tenant/subscription mismatch and never signs anyone in. Its private state file
allows interrupted application creation to be reconciled before another create.

```powershell
python scripts/setupReviewAuth.py --tenant $env:AZURE_TENANT_ID --subscription $env:AZURE_SUBSCRIPTION_ID --environment $env:AZURE_ENV_NAME --hostname $env:FUNCTION_HOSTNAME --role Review.Finance
```

The PowerShell and Bash entry points are `scripts/setupReviewAuth.ps1` and
`scripts/setupReviewAuth.sh`, with the same arguments. The script creates only its
new registration and service principal and stores `REVIEW_AUTH_CLIENT_ID` in the
selected environment. The default supports bearer-token API callers. Add
`--vault <owned-vault-name>` for browser sign-in: it creates a 30-day credential,
stores it in Key Vault, and publishes `REVIEW_AUTH_SECRET_URI`. The deployer's
identity needs permission to write that vault; the app's managed identity needs
permission to read the secret. Rotate the credential before its recorded expiry.
An interrupted secret operation stops for reconciliation rather than creating
unbounded new credentials.

Deploy the main Bicep with those values. Existing installations can apply
`infra/modules/security/review-auth.bicep`, then set `REVIEW_AUTH_MODE=entra`.
For browser sign-in, also set `REVIEW_AUTH_CLIENT_SECRET` to the Key Vault reference
and pass that setting name to the module. Restart after changing settings and
check the input snapshot of a new case: an ARM readback can precede worker refresh.

Assign app roles in Entra to users, groups or application service principals:

| Operation | Required role |
| --- | --- |
| List, read, download, page | `Review.Approver` or `Review.Operator` |
| Approve or reject | `Review.Approver`, plus every matched rule's `approver_role` |
| Retry or cancel | `Review.Operator` |

A caller without a sign-in gets 401; a signed-in caller without the required
role gets 403. The audit actor is the principal's object ID, even if the request
body supplies another name. Two approvals must come from distinct object IDs.
A second approval from the same identity returns 409. If a second person changes
the proposed content, earlier approvals are cleared so both approve the same revision.

For a bearer token acquired for `api://<application-client-id>`:

```powershell
$headers = @{ Authorization = "Bearer $env:REVIEW_ACCESS_TOKEN" }
Invoke-RestMethod -Method Get -Uri "$env:REVIEW_URL/reviews?status=awaiting_review&limit=50" -Headers $headers -TimeoutSec 30
```

## Optional page and notifications

Set `REVIEW_PAGE_ENABLED=true` to serve `/api/review`; the default is 404. The
page uses the same permissions as the API. In browser mode, first visit
`https://<function-host>/.auth/login/aad?post_login_redirect_uri=/api/review`.
It lists cases, downloads the original, edits proposed JSON, and submits the
four commands. Key-mode users can enter a key held only in page memory. The
server still enforces permissions; hiding a button is not authorization.

`REVIEW_NOTIFY_URL` is optional. Store its HTTPS address in Key Vault and set
`REVIEW_NOTIFY_SECRET_URI` for Bicep, or configure an equivalent Key Vault app
setting reference. The address is read inside the activity and is never saved
in the orchestration input. The trigger snapshots whether notifications are on.
An unresolved reference or a delivery error is retried and recorded as
`notification_failed`; review can still finish. Receivers should deduplicate the
stable `notification_id` or `Idempotency-Key` header.

Events are `opened`, `step_failed`, `reminder` and `closed`. Messages contain the
case ID, filename, status, due date, rule names/operators and API/page links.
They exclude observed field values, original/model output, corrections and
comments. Filenames can themselves be sensitive, so choose the receiver accordingly.
`remind_every_hours` accepts decimals and is capped to a 24-hour timer tick;
the final timeout wins over another reminder. Evaluation never calls this activity.

For private networking, reviewers must reach the app through the customer's
approved network path. Allow the chosen webhook destination through outbound
controls. A public Power Automate flow cannot directly call a private app;
use a network-integrated Logic App or an appropriate API Management deployment.

## Teams recipe

This connection needs a person to create and authorize the Power Automate flow.

1. Add an HTTP request trigger for the notification metadata above. Store its
   callback address in Key Vault as the notification secret.
2. On `opened` or `reminder`, post an Adaptive Card to the chosen Teams channel.
   Show the filename, reasons without values, due time, and review-page link.
3. Use the responder's delegated Entra identity to call the decision route with
   Approve or Reject. An application credential represents the application,
   not the Teams responder; do not pass a typed name as proof of identity.
4. For corrections, send the reviewer to the page. Display 409 as an already
   decided case, and reconcile a 503 acknowledgement timeout by reading the case.
5. On `closed`, update the card with the final status. Deduplicate notification IDs.

Validate the flow's connection identity and role assignments with two different
reviewers before using two-person approval. The repository's unit tests do not
prove a human Teams or browser experience.
