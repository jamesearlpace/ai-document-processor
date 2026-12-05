import os
import logging
import azure.functions as func
import azure.durable_functions as df
from azure.durable_functions import RetryOptions
from activities import runDocIntel, callAiFoundry, writeToBlob, speechToText, callFoundryMultiModal
from configuration import Configuration
from pipelineUtils.blob_functions import BlobMetadata
from health import bp as health_routes

config = Configuration()
app = df.DFApp(http_auth_level=func.AuthLevel.FUNCTION)


def snapshot_input(blob):
    # Settings are inputs to replay, not reads made while replaying an orchestration.
    return {**blob, 'settings': {
        'multi_modal': config.read_env_boolean('AOAI_MULTI_MODAL'),
        'ai_vision': config.read_env_boolean('AI_VISION_ENABLED'),
        'keep_folders': config.read_env_boolean('OUTPUT_KEEP_FOLDERS'),
        'output_container': config.get_value('FINAL_OUTPUT_CONTAINER', 'silver')}}


async def _handle_blob_trigger(blob, client):
    metadata = BlobMetadata(name=blob.name, container='bronze', uri=blob.uri)
    instance_id = await client.start_new('process_blob', client_input=snapshot_input(metadata.to_dict()))
    logging.info('Started document case %s', instance_id)


@app.function_name(name='start_orchestrator_on_blob')
@app.blob_trigger(arg_name='blob', path='bronze/{name}', connection='DataStorage', source='EventGrid')
@app.durable_client_input(client_name='client')
async def start_orchestrator_blob(blob: func.InputStream, client: df.DurableOrchestrationClient):
    await _handle_blob_trigger(blob, client)


if os.getenv('AZURE_FUNCTIONS_ENVIRONMENT') == 'Development':
    @app.function_name(name='start_orchestrator_on_blob_local')
    @app.blob_trigger(arg_name='blob', path='bronze/{name}', connection='DataStorage')
    @app.durable_client_input(client_name='client')
    async def start_orchestrator_blob_local(blob: func.InputStream, client: df.DurableOrchestrationClient):
        await _handle_blob_trigger(blob, client)


@app.route(route='client')
@app.durable_client_input(client_name='client')
async def start_orchestrator_http(req: func.HttpRequest, client):
    try:
        body = req.get_json()
        if not isinstance(body, dict) or not isinstance(body.get('name'), str) or not body['name']:
            raise ValueError('name is required')
    except ValueError:
        return func.HttpResponse('A JSON object with a document name is required.', status_code=400)
    blob = snapshot_input({'name': body['name'], 'container': 'bronze', 'uri': body.get('uri')})
    instance_id = await client.start_new('process_blob', client_input=blob)
    return client.create_check_status_response(req, instance_id)


def process_document(context):
    blob = context.get_input()
    settings = blob.get('settings', {})
    extension = blob.get('name', '').lower().rsplit('.', 1)[-1]
    audio = {'wav', 'mp3', 'opus', 'ogg', 'flac', 'wma', 'aac', 'webm'}
    documents = {'pdf', 'docx', 'doc', 'xlsx', 'pptx', 'jpg', 'jpeg', 'png', 'tiff', 'bmp'}
    retry = RetryOptions(first_retry_interval_in_milliseconds=5000, max_number_of_attempts=5)
    if settings.get('multi_modal') and extension in callFoundryMultiModal.IMAGE_TYPES:
        output = yield context.call_activity_with_retry('callAoaiMultiModal', retry,
                                                       {**blob, 'instance_id': context.instance_id})
    else:
        if settings.get('ai_vision'):
            result = {'status': 'unsupported_configuration',
                      'error': 'AI_VISION_ENABLED=true is unsupported; use Document Intelligence or AOAI_MULTI_MODAL'}
            context.set_custom_status(result)
            return result
        if extension in audio:
            activity = 'speechToText'
        elif extension in documents:
            activity = 'runDocIntel'
        else:
            return {'status': 'skipped', 'error': 'Unsupported file type: ' + extension}
        text = yield context.call_activity_with_retry(activity, retry, blob)
        output = yield context.call_activity_with_retry('callAoai', retry,
                                                        {'text_result': text, 'instance_id': context.instance_id})
    written = yield context.call_activity_with_retry('writeToBlob', retry, {
        'json_str': output, 'blob_name': blob['name'], 'source_container': blob['container'],
        'final_output_container': settings.get('output_container', 'silver'),
        'keep_folders': settings.get('keep_folders', False)})
    return {'blob': blob, 'text_result': output, 'task_result': written}


@app.function_name(name='process_blob')
@app.orchestration_trigger(context_name='context')
def process_blob(context):
    return (yield from process_document(context))


app.register_functions(runDocIntel.bp)
app.register_functions(callAiFoundry.bp)
app.register_functions(writeToBlob.bp)
app.register_functions(speechToText.bp)
app.register_functions(callFoundryMultiModal.bp)
app.register_functions(health_routes)
