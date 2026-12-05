"""Configuration with explicit local/hosted identities and no secret logging."""
import logging
import os
from threading import Lock
from azure.identity import AzureCliCredential, ManagedIdentityCredential
from azure.appconfiguration.provider import AzureAppConfigurationKeyVaultOptions, load

logging.getLogger('azure.identity').setLevel(logging.WARNING)
logging.getLogger('azure.core.pipeline.policies.http_logging_policy').setLevel(logging.WARNING)


class Configuration:
    _cached = None
    _lock = Lock()

    def __init__(self):
        with self._lock:
            if Configuration._cached is None:
                tenant = os.getenv('AZURE_TENANT_ID')
                if os.getenv('AZURE_FUNCTIONS_ENVIRONMENT') == 'Development':
                    if not tenant:
                        raise ValueError('AZURE_TENANT_ID is required for local Azure CLI authentication')
                    credential = AzureCliCredential(tenant_id=tenant)
                else:
                    credential = ManagedIdentityCredential(client_id=os.getenv('AZURE_CLIENT_ID'))
                endpoint = os.getenv('APP_CONFIGURATION_URI')
                connection = os.getenv('AZURE_APPCONFIG_CONNECTION_STRING')
                vault = AzureAppConfigurationKeyVaultOptions(credential=credential)
                try:
                    if endpoint:
                        provider = load(endpoint=endpoint, credential=credential, key_vault_options=vault)
                    elif connection:
                        provider = load(connection_string=connection, key_vault_options=vault)
                    else:
                        provider = {}
                except Exception as error:
                    raise RuntimeError('App Configuration could not be loaded (' + type(error).__name__ + ')') from None
                Configuration._cached = (credential, provider)
            self.credential, self.config = Configuration._cached

    def get_value(self, key: str, default=None):
        if not key:
            raise ValueError('The configuration key is required')
        allow_env = os.getenv('allow_environment_variables', 'true').lower() in ('true', '1', 'yes')
        value = os.getenv(key) if allow_env else None
        if value is None:
            # Missing keys in the cached mapping do not need network retries.
            value = self.config.get(key)
        if value is not None:
            return value
        if default is not None:
            return default
        raise ValueError(f'The configuration variable {key} was not found')

    def read_env_variable(self, name, default=None):
        value = self.get_value(name, default)
        return str(value).strip() if value is not None else default

    def read_env_list(self, name):
        return [item.strip() for item in self.get_value(name, '').split(',') if item.strip()]

    def read_env_boolean(self, name, default=False):
        return str(self.get_value(name, str(default))).strip().lower() in ('true', '1', 'yes')
