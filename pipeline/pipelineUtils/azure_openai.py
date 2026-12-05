from openai import AzureOpenAI
from azure.identity import get_bearer_token_provider
from configuration import Configuration
from pipelineUtils.db import save_chat_message
from pipelineUtils.content_logging import log_content

config = Configuration()


def run_prompt(pipeline_id, system_prompt, user_prompt, base64_images=None, response_schema=None):
    provider = get_bearer_token_provider(config.credential, 'https://cognitiveservices.azure.com/.default')
    client = AzureOpenAI(azure_ad_token_provider=provider,
                         api_version=config.get_value('OPENAI_API_VERSION', '2024-10-21'),
                         azure_endpoint=config.get_value('OPENAI_API_BASE'), timeout=120)
    content = user_prompt
    if base64_images:
        content = [{'type': 'text', 'text': user_prompt}] + [
            {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + image}}
            for image in base64_images]
    log_content('User prompt', user_prompt)
    log_content('System prompt', system_prompt)
    save_chat_message(pipeline_id, 'system', system_prompt)
    save_chat_message(pipeline_id, 'user', user_prompt)
    options = {}
    if response_schema:
        options['response_format'] = {'type': 'json_schema', 'json_schema': {
            'name': 'extracted_document', 'strict': True, 'schema': response_schema}}
    response = client.chat.completions.create(model=config.get_value('OPENAI_MODEL'), messages=[
        {'role': 'system', 'content': system_prompt}, {'role': 'user', 'content': content}], **options)
    answer = response.choices[0].message.content
    if answer is None:
        raise ValueError('The model returned no text output')
    usage = {'prompt_tokens': response.usage.prompt_tokens,
             'completion_tokens': response.usage.completion_tokens,
             'total_tokens': response.usage.total_tokens, 'model': response.model}
    save_chat_message(pipeline_id, 'assistant', answer, usage)
    return answer
