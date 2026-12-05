import azure.durable_functions as df
from pipelineUtils.prompts import load_prompts
from pipelineUtils.azure_openai import run_prompt

bp = df.Blueprint()


def strip_json_fence(value):
    value = value.strip()
    if value.startswith('```json') and value.endswith('```'):
        return value[7:-3].strip()
    return value


@bp.function_name('callAoai')
@bp.activity_trigger(input_name='inputData')
def run(inputData: dict):
    prompt = load_prompts(inputData.get('prompt_file'), fallback=bool(inputData.get('prompt_file')))
    user = prompt['user_prompt'] + '\n\n' + inputData.get('text_result', '')
    return strip_json_fence(run_prompt(inputData['instance_id'], prompt['system_prompt'], user,
                                      response_schema=prompt.get('response_schema')))
