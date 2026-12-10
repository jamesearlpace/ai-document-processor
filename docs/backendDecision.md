# Optional Durable Task Scheduler backend

Azure Storage remains the default. Set `DURABLE_BACKEND=durableTaskScheduler`
to provision the optional managed scheduler and its `documentprocessor` task hub.
It uses the Function app's existing user-assigned identity, with Durable Task Data
Contributor scoped to that hub. No engine or orchestrator changes are required.

An alternate app uses its generated hub name. The scheduler module emits the same
lowercase name in `DURABLE_TASK_HUB_NAME`, the host hub setting, `TASKHUB_NAME` and
the managed-identity connection string. This avoids the observed scheduler data-plane
`InvalidArgument` error for a mixed-case generated name. The ARM hub resource name
and its role-assignment scope retain their existing casing; no hub/state migration
is performed. The default `documentprocessor` and Azure Storage hub names are
unchanged. Names must also meet the [Functions task-hub limits](https://learn.microsoft.com/en-us/azure/durable-task/common/durable-task-hubs#task-hub-names).

Drain existing orchestrations before switching in either direction. State does not
migrate, and there is no automatic fallback. Use a separate test environment first.

```sh
azd env set DURABLE_BACKEND durableTaskScheduler --no-prompt
azd provision --no-prompt
azd deploy --no-prompt
```

`DURABLE_SCHEDULER_SKU` defaults to `Consumption`. For `Dedicated`, set
`DURABLE_SCHEDULER_CAPACITY` to 1–3. Scheduler charges are additional to Functions,
Storage and model charges. Verify regional availability and quota before provisioning.

The template adds app settings overriding the Durable provider to `azureManaged`,
the hub name, managed identity connection and extension bundle minimum 4.32.0.
`pipeline/host.json` and `AzureWebJobsStorage` remain unchanged. Host storage is still
required. Microsoft's [quickstart](https://learn.microsoft.com/en-us/azure/durable-task/scheduler/quickstart-durable-task-scheduler)
includes Flex Consumption; this repository also supports Dedicated hosting.

With network isolation, the scheduler has public access disabled, a `scheduler`
private endpoint, a DNS zone group and VNet links. Commercial Azure defaults to
`privatelink.durabletask.io`. Verify the zone names against the scheduler's
`privateLinkResources` response; `durableSchedulerDnsZones` accepts alternatives.
A reused VNet needs `DURABLE_SCHEDULER_SUBNET_ID` pointing to its private endpoint
subnet. Existing custom DNS must forward the scheduler zone to Azure DNS.
The dashboard also needs a network path to that endpoint and a signed-in identity
with an appropriate scheduler data role; the app's role does not grant a person access.
See Microsoft's [private endpoint guidance](https://learn.microsoft.com/en-us/azure/durable-task/scheduler/durable-task-scheduler-private-endpoints).

After deployment, check the live provider settings, approved private endpoint and
DNS resolution from the client network. Process a clean document through rule
release, then a document that waits for review. Restart the app while that case
waits and approve it using the [review smoke check](humanReview.md).
The instance ID must stay the same, the output must reach `gold`, and the scheduler
dashboard must show both instances. Repeat on the intended hosting plan.
Compilation and unit tests alone do not establish these cloud results.

The module uses the stable [scheduler API](https://learn.microsoft.com/en-us/azure/templates/microsoft.durabletask/2026-02-01/schedulers)
and [task hub API](https://learn.microsoft.com/en-us/azure/templates/microsoft.durabletask/2026-02-01/schedulers/taskhubs).
The [Functions host overrides](https://learn.microsoft.com/en-us/azure/azure-functions/functions-host-json#override-hostjson-values)
keep backend selection out of pipeline code.
