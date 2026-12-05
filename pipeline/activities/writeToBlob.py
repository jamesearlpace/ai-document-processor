from pathlib import PurePosixPath
import azure.durable_functions as df
from pipelineUtils.blob_functions import write_to_blob

bp = df.Blueprint()


def output_path(name, container='bronze', keep_folders=False, version=None):
    name = name.removeprefix(container + '/')
    if keep_folders:
        return name + ('.' + version if version else '') + '-output.json'
    return PurePosixPath(name).stem + '-output.json'


@bp.function_name('writeToBlob')
@bp.activity_trigger(input_name='args')
def write_to_blob_activity(args: dict):
    path = output_path(args['blob_name'], args.get('source_container', 'bronze'),
                       args.get('keep_folders', False), args.get('review_version'))
    write_to_blob(args['final_output_container'], path, args['json_str'].encode('utf-8'))
    return {'success': True, 'blob_name': args['blob_name'], 'output_blob': path}
