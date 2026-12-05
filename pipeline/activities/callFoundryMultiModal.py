import base64
from pathlib import PurePosixPath
import fitz
import azure.durable_functions as df
from pipelineUtils.prompts import load_prompts
from pipelineUtils.blob_functions import get_blob_content
from pipelineUtils.azure_openai import run_prompt
from activities.callAiFoundry import strip_json_fence

bp = df.Blueprint()
IMAGE_TYPES = {'pdf', 'png', 'jpg', 'jpeg', 'tiff', 'bmp'}


def convert_to_base64_images(blob_input):
    name = blob_input['name']
    container = blob_input['container']
    name = name.removeprefix(container + '/')
    extension = PurePosixPath(name).suffix.lower().lstrip('.')
    if extension not in IMAGE_TYPES:
        raise ValueError(f'Unsupported multimodal file type: {extension}')
    content = get_blob_content(container, name, blob_input.get('source_etag'))
    with fitz.open(stream=content, filetype=extension) as document:
        return [base64.b64encode(page.get_pixmap().tobytes('png')).decode('ascii') for page in document]


@bp.function_name('callAoaiMultiModal')
@bp.activity_trigger(input_name='blob_input')
def run(blob_input: dict):
    images = convert_to_base64_images(blob_input)
    prompt = load_prompts(blob_input.get('prompt_file'), fallback=bool(blob_input.get('prompt_file')))
    return strip_json_fence(run_prompt(blob_input['instance_id'], prompt['system_prompt'],
                                      prompt['user_prompt'], base64_images=images,
                                      response_schema=prompt.get('response_schema')))
