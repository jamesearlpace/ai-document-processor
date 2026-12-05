"""Load customer prompts from the configured blob."""
import yaml
from azure.core.exceptions import ResourceNotFoundError
from configuration import Configuration
from pipelineUtils.blob_functions import get_blob_content

config = Configuration()


def load_prompts_from_blob(prompt_file):
    prompts = yaml.safe_load(get_blob_content('prompts', prompt_file).decode('utf-8'))
    if not isinstance(prompts, dict):
        raise ValueError('PROMPT_FILE must contain a YAML mapping')
    for key in ('system_prompt', 'user_prompt'):
        if not isinstance(prompts.get(key), str):
            raise ValueError(f'PROMPT_FILE requires a string {key}')
    return prompts


def load_prompts(prompt_file=None, fallback=False):
    prompt_file = prompt_file or config.get_value('PROMPT_FILE')
    if not prompt_file:
        raise ValueError('PROMPT_FILE is not set')
    if prompt_file.upper() == 'COSMOS':
        raise ValueError('PROMPT_FILE=COSMOS is unsupported; use a YAML blob path in the prompts container')
    try:
        return load_prompts_from_blob(prompt_file)
    except ResourceNotFoundError:
        if not fallback:
            raise
        return load_prompts()
