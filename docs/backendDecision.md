# Durable backend decision

This preview keeps the Azure Storage Durable backend. It does not expose a Durable
Task Scheduler switch or provision a scheduler.

The proposed option requires a deployment, clean release, waiting review, restart
and approval under the same instance ID, plus a visible scheduler dashboard. The
test tenant returned a revoked-session authentication challenge before this work
could be exercised. No scheduler deployment or dashboard test was attempted. The
option therefore did not meet its release condition and is left out.

Revisit the option only with a valid test identity, available quota, a compatible
extension bundle, and explicit verification on the selected hosting plan. Check
private endpoints from within an isolated network when that option is used.
Existing orchestration instances do not migrate between backends; drain them and
retain their audit records before any backend change. There is no automatic
fallback from one state store to another.

This decision does not claim a platform limitation. It records an unverified
optional integration and preserves the existing backend for this preview.
