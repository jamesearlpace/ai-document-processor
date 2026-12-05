import json
import logging
import azure.durable_functions as df
from pipelineUtils.review_store import write_record

bp = df.Blueprint()


@bp.function_name(name='updateReview')
@bp.activity_trigger(input_name='record')
def run(record: dict):
    result = write_record(record)
    event = record['history'][-1]
    logging.info(json.dumps({'case_id': record['id'], 'event': event['event'],
                             'status': record['status'], 'actor': event.get('actor')}))
    if event['event'] == 'retry':
        logging.info('Retry attempt requested for activity %s in case %s', record['failure']['step'], record['id'])
    return result
