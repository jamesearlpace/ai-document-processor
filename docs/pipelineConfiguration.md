# Pipeline options

The default path extracts text with Document Intelligence, calls the model once,
and writes a JSON file to `silver`. Audio files use Speech instead of Document
Intelligence. Runtime settings are captured when an instance starts, so a replay
uses the same routing and output options.

| Setting | Default | Effect |
| --- | --- | --- |
| `AOAI_MULTI_MODAL` | `false` | Convert PDF pages and supported images to PNG and send them directly to the model. |
| `AI_VISION_ENABLED` | `false` | Currently returns an explicit unsupported-configuration status. Use Document Intelligence or multimodal mode. |
| `LOG_CONTENT` | `false` | Opt in to logging extracted text and prompts. Enable only for synthetic test data. |
| `OUTPUT_KEEP_FOLDERS` | `false` | Preserve input folders and the extension in output names. |
| `OPENAI_API_VERSION` | `2024-10-21` | Azure OpenAI API version. |

For example, `bronze/a/x.pdf` produces `silver/x-output.json` by default.
With folder preservation enabled it produces `silver/a/x.pdf-output.json`.
The full name avoids collisions between folders and file types.

Configuration is cached once per worker process. Restart the app after changing
App Configuration values. App settings take precedence unless
`allow_environment_variables=false`. Local development requires an explicit
`AZURE_TENANT_ID` and an authenticated Azure CLI profile. Hosted workers use only
their managed identity. Configuration errors do not include connection strings.

`PROMPT_FILE=COSMOS` is unsupported and reports the setting by name. Use the YAML
prompt in the configured prompt container instead. Blank Document Intelligence
results are treated as empty text.

The main infrastructure template exposes `multiModal`, `ai_vision_enabled`,
`logContent`, and `outputKeepFolders`. To update an existing app's options while
preserving its runtime settings, use the smaller template:

```powershell
az deployment group create --subscription $env:AZURE_SUBSCRIPTION_ID --resource-group $env:AZURE_RESOURCE_GROUP --name pipeline-options --template-file infra/pipeline-settings.bicep --parameters functionAppName=$env:PROCESSING_FUNCTION_APP_NAME buildCommit=$env:BUILD_COMMIT multiModal=true
```

Run `python -m pytest -q` and `python -m ruff check .` before deployment. The unit
tests cover blank extraction, image conversion, configuration errors, routing,
output names and content logging. Cloud checks and extraction accuracy require
the deployed environment; see [evaluation.md](evaluation.md).
