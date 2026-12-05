# Azure infrastructure

`main.bicep` is a **resource-group-scope** template. `main.parameters.json` maps
Azure Developer CLI environment values into its parameters. Run the project from
the repository root so `azure.yaml` can locate the templates and deployment hooks.

Use the root [README](../README.md) for initial setup and
[configuration reference](../docs/pipelineConfiguration.md) for pipeline settings.
There is no `.env.example` in this repository. Azure Developer CLI maintains the
selected environment under the ignored `.azure/` directory; do not commit that
directory, credentials, private deployment outputs or customer documents.

## Deploy an already configured environment

Install the Python development requirements from the repository root and use a
clean committed checkout. Select an existing environment and explicitly configure
its tenant, subscription, resource group, region and deploying principal before
provisioning. The CLI identity must already be authenticated to that tenant and
subscription. Authentication failure requires a person; unattended commands must
not sign in, switch accounts or fall back to another identity.

For an existing configured environment:

```sh
azd provision --no-prompt
azd deploy --no-prompt
```

These commands create or update resources in the selected environment. Review its
scope, quota and existing state first. Use your organization's approved identity
wrapper and execution timeout. The hooks compare the active CLI identity with the
selected environment and have a bounded timeout. See
[evaluation](../docs/evaluation.md) for `EVAL_ON_DEPLOY`, exit codes and the
required Python environment.

Provisioning preserves existing prompt and review files. Publish an intentional
prompt or rules change separately. Deployment stamps the current commit and
continues to the optional evaluation even when Event Grid is already configured.
Do not redeploy an operation whose acknowledgement was lost until its live state
has been reconciled.

## Template options and limits

Read `main.parameters.json` for the current environment variable names and
`main.bicep` for types, defaults and allowed values. The template supports Flex
Consumption and Dedicated hosting, resource reuse and optional network isolation.
Availability and quota must be checked in the intended subscription and region.
Template compilation is not evidence that either hosting plan or an isolated
network has been exercised.

The data-account template includes seven-day `_eval/` cleanup for new accounts.
For reused accounts, merge the rule deliberately with their existing lifecycle
policy. Review records and Durable history have separate retention settings;
see [human review](../docs/humanReview.md).

Before changing replay-sensitive orchestration code or its state backend, stop new
ingestion and drain existing cases. The open-review command does not enumerate
all processing orchestrations without review records; inspect Durable state too.

## Local template validation

With Bicep installed, compile from the repository root:

```sh
bicep build infra/main.bicep --outfile build/main.json
```

Create the ignored `build/` directory first if needed. This compiles the template;
it does not perform an Azure validation or deployment. Network-restricted machines
with cached modules can add `--no-restore`.

`deploy.sh` is retained as a legacy script. Its subscription-scope invocation and
interactive account setup have not been updated for this resource-group template;
it is not the supported deployment path for the review preview. Use the project
Azure Developer CLI workflow above. Do not adapt old subscription deployment
examples by guessing parameters.

Keep the test deployment running only as long as needed. Cleanup is a separate,
explicit operation against the exact resource group created for that environment.
The deployment hooks never delete unrelated resources or change access to them.
