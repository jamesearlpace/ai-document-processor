# Automatic ingestion with private endpoints

The supported automatic blob-ingestion configurations are:

| Function hosting | Public endpoint | `BLOB_TRIGGER_SOURCE` | Support |
| --- | --- | --- | --- |
| Dedicated or Flex Consumption | Enabled | `EventGrid` (default) | Existing event-driven ingestion |
| Dedicated | Disabled | `LogsAndContainerScan` | Private polling ingestion |
| Dedicated | Disabled | `EventGrid` | Refused: Event Grid cannot reach the app |
| Flex Consumption | Disabled | Either source | Refused: private push is unavailable and Flex does not support polling |

Event Grid push does not deliver through private endpoints. VNet integration
provides outbound connectivity; it does not provide Event Grid an inbound path.
See the [Event Grid private-endpoint limitation](https://learn.microsoft.com/en-us/azure/event-grid/managed-service-identity#private-endpoints)
and [Flex migration guidance](https://learn.microsoft.com/en-us/azure/azure-functions/migration/migrate-plan-consumption-to-flex).

Start from a clean committed checkout and an initialized azd environment. Install
the [deployment tool prerequisites](evaluation.md) in the Python environment used
by the hooks (`PYTHON`, or `python` on PATH). For a private deployment, set these
options before provisioning:

```sh
azd env set AZURE_NETWORK_ISOLATION true --no-prompt
azd env set FUNCTION_APP_HOST_PLAN Dedicated --no-prompt
azd env set BLOB_TRIGGER_SOURCE LogsAndContainerScan --no-prompt
```

If deploying the optional jump VM, replace `YOUR_GITHUB_OWNER` below with the owner
of your published fork. That repository must contain the current checkout's commit
and be reachable from the VM. Pin the bootstrap to the full 40-character commit
returned by `git rev-parse HEAD`; a branch name or an unpublished local commit
cannot bootstrap the VM. These commands work in PowerShell and Bash:

```sh
azd env set AZURE_DEPLOY_VM true --no-prompt
azd env set VM_SOURCE_REPOSITORY "YOUR_GITHUB_OWNER/ai-document-processor" --no-prompt
azd env set VM_SOURCE_COMMIT "$(git rev-parse HEAD)" --no-prompt
```

If using an existing VNet-connected runner instead, set `AZURE_DEPLOY_VM=false`;
the VM source settings are not needed. Then provision and deploy from the selected
private-network runner using the same azd environment:

```sh
azd provision --no-prompt
azd deploy --no-prompt
```

Run deployment hooks and data-plane tools from a host with access to the private
services. The template keeps the Function public endpoint disabled. Startup,
preprovision and predeploy checks reject unsupported combinations. Direct ARM
deployers must supply the same Bicep parameters and run the hooks; do not bypass
their compatibility check when publishing application code.

Polling reads new or changed blobs over the existing Storage private endpoint and
calls the same handler, review snapshot and case-start logic. It can also discover
existing blobs. Microsoft lists polling latency as up to ten minutes and does not
recommend it for high-scale containers (over 100,000 blobs or over 100 updates per
second). It does not support blob-only or hierarchical-namespace storage accounts.
The template's general-purpose storage account fits this path. Adjust evaluation
timeouts for polling latency. See the [trigger comparison](https://learn.microsoft.com/en-us/azure/azure-functions/storage-considerations#trigger-on-a-blob-container).

The deployment hook verifies the live source, stamps `BUILD_COMMIT`, and continues
to evaluation when enabled. It creates no Event Grid webhook for polling and
refuses to proceed if subscriptions remain on the bronze system topic. Drain
existing work and reconcile old subscriptions/listeners deliberately before
switching. The hook never deletes a subscription automatically. A Development
host with the production source set to polling registers just one polling listener.

To preserve an existing empty app/plan while creating a separate Dedicated app in
the same environment, set `HOSTING_PLAN_NAME_OVERRIDE` and
`PROCESSING_FUNCTION_APP_NAME_OVERRIDE` to new names before provisioning. If the
original Flex app is still integrated, also set `PRESERVE_FLEX_INTEGRATION=true`:
this keeps its `appServicesSubnet` delegation and puts the Dedicated app on the
existing `appIntSubnet` delegated to `Microsoft.Web/serverFarms`. An alternate app
gets a distinct private endpoint name; the original endpoint is retained. Defaults
are empty and retain the original names. An alternate app gets deterministic,
distinct Functions host and Durable hub IDs, avoiding shared-host-storage state
collisions. The `PROCESSING_FUNCTION_APP_NAME` output selects the exact azd service
resource, so identical service tags do not select the old app. Keep only one active
bronze listener; a separate hub does not prevent two apps from processing one upload.
Do not change existing host or hub IDs with unfinished work.

To verify automatic ingestion, upload a fresh marked blob to `bronze` from within
the private network and observe a new orchestration without calling `/api/client`.
Exercise both rule release and waiting review, then restart and approve the waiting
case using its unchanged instance ID. Direct API tests are useful separately but
do not establish upload-trigger behavior. Repeat the public Event Grid smoke checks
on the other hosting plan; no fully private Flex support is claimed here.

## Private App Configuration initialization

Public stores retain their existing ARM key-value deployment. Private stores omit
those child writes: ARM deployment to a private store requires additional ARM
private-link infrastructure, not just the App Configuration private endpoint.
See [Microsoft's deployment overview](https://learn.microsoft.com/en-us/azure/azure-app-configuration/quickstart-deployment-overview).
The `appconfig` nested deployment instead exposes `privateSeed`, generated from the
same settings and Key Vault reference arrays. It contains reference URIs, never
resolved Key Vault secret values. Do not print or export the output into logs.

The postprovision hook seeds the store from a VNet-connected runner and verifies
every value and content type. The optional VM bootstrap runs the same command
after installing the pinned tool dependencies. With no VM, the provisioning
principal defaults to `AZURE_PRINCIPAL_ID`/`AZURE_PRINCIPAL_TYPE`. With a VM, it
defaults to that VM's managed identity. To use another VNet runner, select
`APP_CONFIG_PROVISIONING_PRINCIPAL_ID` and `APP_CONFIG_PROVISIONING_PRINCIPAL_TYPE`
before provisioning and run the hook as that identity. If a VM is also installed,
its bootstrap will stop at seeding when it is not the selected provisioning
identity; run the seed from the selected runner instead.

For an existing VM bootstrapped from an earlier source commit, check out the new
published commit, install `pipeline/requirements-dev.txt`, and run:

```sh
python scripts/seedAppConfig.py --tenant <tenant-id> --subscription <subscription-id> --resource-group <resource-group> --timeout-seconds 600
```

The tool requires the selected CLI tenant, subscription and provisioning principal,
and private DNS resolution. It retries role-propagation 403 responses for at most
ten minutes; wrong identity or public DNS stops immediately. Writes are idempotent,
preserve tags and Key Vault reference content types, and use ETags for existing
keys. Concurrent edits fail instead of being overwritten; unrelated keys remain.
The template grants the provisioner App Configuration Data Owner on that store and
the runtime identity Data Reader on that store. Incremental ARM deployment does not
remove older role assignments: reconcile any legacy resource-group Data Owner
grants explicitly when upgrading an existing private environment.

`ALLOW_STORAGE_KEY_ACCESS` remains `false` by default and now reaches both the data
and Functions host storage accounts. Set it explicitly only when key access is
required; it does not change network access or enable anonymous blob access.
