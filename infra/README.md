# Azure infrastructure

`main.bicep` is a **resource-group-scope** template. `main.parameters.json` maps
Azure Developer CLI environment values into its parameters. Run the project from
the repository root so `azure.yaml` can locate the templates and deployment hooks.

Use the root [README](../README.md) for initial setup and
[configuration reference](../docs/pipelineConfiguration.md) for pipeline settings.
Azure Developer CLI maintains the selected environment under the ignored `.azure/`
directory; do not commit that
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
wrapper and execution timeout. Inspect the hooks in the branch you are deploying;
they evolve separately from the template. See [evaluation](../docs/evaluation.md)
for the required Python environment and live scoring command. Do not redeploy an
operation whose acknowledgement was lost until its live state has been reconciled.

## Template options and limits

Read `main.parameters.json` for the current environment variable names and
`main.bicep` for types, defaults and allowed values. The template supports Flex
Consumption and Dedicated hosting, resource reuse and optional network isolation.
Availability and quota must be checked in the intended subscription and region.
Template compilation is not evidence that either hosting plan or an isolated
network has been exercised.

For reused accounts, review lifecycle and retention changes deliberately against
existing policies. Later feature branches may add additional retention settings;
their documentation must be checked at the commit being deployed.

Before changing replay-sensitive orchestration code or its state backend, stop new
ingestion and drain existing cases. Inspect Durable state to identify processing
or waiting orchestration instances.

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
