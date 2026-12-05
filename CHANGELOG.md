# Changelog

## Unreleased pipeline fixes

App Configuration connection strings are no longer logged by the configuration
fallback. The original leak required that fallback path; standard deployments
that successfully use the endpoint and managed identity did not log the string.
Regression checks use a fake value with the endpoint setting absent.

Document and prompt content logging is now opt-in through `LOG_CONTENT`, which
defaults to `false`. Durable input and output tracing is disabled by default.
