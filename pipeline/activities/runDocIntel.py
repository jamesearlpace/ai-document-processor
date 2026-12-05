import azure.durable_functions as df
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
from configuration import Configuration
from pipelineUtils.blob_functions import get_blob_content
from pipelineUtils.content_logging import log_content

config = Configuration()
bp = df.Blueprint()


def normalize_blob_name(container, raw_name):
    return raw_name.removeprefix(container + '/')


def paragraphs_text(result):
    return '\n'.join(paragraph.content for paragraph in (result.paragraphs or []))


@bp.function_name('runDocIntel')
@bp.activity_trigger(input_name='blob_input')
def extract_text_from_blob(blob_input: dict):
    client = DocumentIntelligenceClient(endpoint=config.get_value('AI_SERVICES_ENDPOINT'),
                                       credential=config.credential)
    content = get_blob_content(blob_input['container'], normalize_blob_name(blob_input['container'], blob_input['name']),
                               blob_input.get('source_etag'))
    result = client.begin_analyze_document('prebuilt-read', AnalyzeDocumentRequest(bytes_source=content)).result()
    text = paragraphs_text(result)
    log_content('Extracted document text', text)
    return text
