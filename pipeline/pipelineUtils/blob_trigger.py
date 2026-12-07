"""Validate blob ingestion settings at startup, outside orchestration replay."""


def blob_trigger_source(settings):
    source = settings.get('BLOB_TRIGGER_SOURCE', 'EventGrid')
    plan = settings.get('FUNCTION_APP_HOST_PLAN', '')
    isolated = str(settings.get('AZURE_NETWORK_ISOLATION', 'false')).lower() == 'true'
    if source not in ('EventGrid', 'LogsAndContainerScan'):
        raise ValueError('BLOB_TRIGGER_SOURCE must be EventGrid or LogsAndContainerScan')
    if source == 'LogsAndContainerScan' and plan == 'FlexConsumption':
        raise ValueError('FlexConsumption does not support polling blob triggers; use Dedicated for private ingestion')
    if isolated and (plan != 'Dedicated' or source != 'LogsAndContainerScan'):
        raise ValueError('Private automatic blob ingestion requires FUNCTION_APP_HOST_PLAN=Dedicated and '
                         'BLOB_TRIGGER_SOURCE=LogsAndContainerScan; Event Grid cannot reach a private-only app')
    return source
