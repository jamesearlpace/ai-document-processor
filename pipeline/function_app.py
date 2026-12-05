import os
import logging
import azure.functions as func
import azure.durable_functions as df
from activities import runDocIntel, callAiFoundry, writeToBlob, speechToText, callFoundryMultiModal
from activities import evaluateReview, updateReview, releaseReview, notifyReview
from configuration import Configuration
from pipelineUtils.blob_functions import BlobMetadata, blob_service_client
from health import bp as health_routes
from review_api import bp as review_routes
from pipelineUtils.review_settings import read_review_settings, source_name
from pipelineUtils.review_flow import begin_review, run_step, review_gate, finish_case, CaseEnded
from pipelineUtils.review_start import start_case
from maintenance import bp as maintenance_routes

config = Configuration()
app = df.DFApp(http_auth_level=func.AuthLevel.FUNCTION)


def snapshot_input(blob):
    # Settings are inputs to replay, not reads made while replaying an orchestration.
    review = read_review_settings(blob['name'], blob.get('container', 'bronze'))
    captured = {**blob, 'review': review, 'settings': {
        'multi_modal': config.read_env_boolean('AOAI_MULTI_MODAL'),
        'ai_vision': config.read_env_boolean('AI_VISION_ENABLED'),
        'keep_folders': config.read_env_boolean('OUTPUT_KEEP_FOLDERS') or review['enabled'] or review['evaluation'],
        'output_container': config.get_value('FINAL_OUTPUT_CONTAINER', 'silver')}}
    if review['evaluation']:
        prefix = '/'.join(source_name(blob['name'], blob.get('container', 'bronze')).split('/')[:2])
        captured['prompt_file'] = prefix + '/prompts.yaml'
    return captured


async def _handle_blob_trigger(blob, client):
    metadata = BlobMetadata(name=blob.name, container='bronze', uri=blob.uri)
    instance_id = await start_case(client, snapshot_input(metadata.to_dict()), blob_service_client)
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
    instance_id = await start_case(client, blob, blob_service_client)
    return client.create_check_status_response(req, instance_id)


def process_document(context):
    blob = context.get_input()
    settings = blob.get('settings', {})
    subject = {'document_name': source_name(blob['name'], blob['container']), 'container': blob['container'],
               'source_etag': blob.get('source_etag'),
               'silver_container': settings.get('output_container', 'silver'),
               'silver_path': writeToBlob.output_path(blob['name'], blob['container'],
                    settings.get('keep_folders', False), blob.get('review_version'))}
    ctl = begin_review(context, blob.get('review'), subject)
    try:
        return (yield from process_steps(context, blob, settings, ctl))
    except CaseEnded as ended:
        yield from finish_case(context, ctl, ended.status,
            {'actor': ended.actor, 'command_id': ended.command_id}, reason=ended.reason)
        return {'case_id': context.instance_id, 'status': ended.status}


def process_steps(context, blob, settings, ctl):
    extension = blob.get('name', '').lower().rsplit('.', 1)[-1]
    audio = {'wav', 'mp3', 'opus', 'ogg', 'flac', 'wma', 'aac', 'webm'}
    documents = {'pdf', 'docx', 'doc', 'xlsx', 'pptx', 'jpg', 'jpeg', 'png', 'tiff', 'bmp'}
    if settings.get('multi_modal') and extension in callFoundryMultiModal.IMAGE_TYPES:
        output = yield from run_step(context, ctl, 'callAoaiMultiModal',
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
        text = yield from run_step(context, ctl, activity, blob)
        output = yield from run_step(context, ctl, 'callAoai',
                                     {'text_result': text, 'instance_id': context.instance_id,
                                      'prompt_file': blob.get('prompt_file')})
    written = yield from run_step(context, ctl, 'writeToBlob', {
        'json_str': output, 'blob_name': blob['name'], 'source_container': blob['container'],
        'final_output_container': settings.get('output_container', 'silver'),
        'keep_folders': settings.get('keep_folders', False), 'review_version': blob.get('review_version')})
    if ctl['enabled']:
        checked = yield from run_step(context, ctl, 'evaluateReview', {
            'output': output, 'rules': ctl['rules'], 'case_id': context.instance_id})
        gate = yield from review_gate(context, ctl, checked['output'], checked['reasons'])
        if gate['status'] != 'approved':
            return {'case_id': context.instance_id, 'status': gate['status']}
        released = yield from run_step(context, ctl, 'releaseReview', {
            'case_id': context.instance_id, 'container': ctl['settings']['release_container'],
            'path': writeToBlob.output_path(blob['name'], blob['container'], True, blob.get('review_version')),
            'output': gate['output'], 'released_by': gate['released_by'],
            'rules_version': ctl['settings']['rules_version'],
            'released_at': context.current_utc_datetime.isoformat()})
        yield from finish_case(context, ctl, 'completed', gold_path=released['path'],
                               gold_container=released['container'], released_by=gate['released_by'])
        return {'case_id': context.instance_id, 'status': 'completed', 'release': released}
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
app.register_functions(evaluateReview.bp)
app.register_functions(updateReview.bp)
app.register_functions(releaseReview.bp)
app.register_functions(review_routes)
app.register_functions(notifyReview.bp)
app.register_functions(maintenance_routes)
