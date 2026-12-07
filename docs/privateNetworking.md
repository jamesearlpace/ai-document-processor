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

For a private deployment, set the options before provisioning:

```sh
azd env set AZURE_NETWORK_ISOLATION true --no-prompt
azd env set FUNCTION_APP_HOST_PLAN Dedicated --no-prompt
azd env set BLOB_TRIGGER_SOURCE LogsAndContainerScan --no-prompt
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
`PROCESSING_FUNCTION_APP_NAME_OVERRIDE` to new names before provisioning. Defaults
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
