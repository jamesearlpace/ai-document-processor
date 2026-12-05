"""One 3,000-document test with a journal. Never automatically repeat a submission."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import sys
import threading
import time
import uuid
import yaml
from makeSampleInvoices import make_invoice
from reviewClient import ReviewClient
from deployHooks import Commands, azure
from reviewTestSupport import parser, clients, save, utc, bounded_wait, run_records, coverage

COUNT = 3000


def validate_rules(rules):
    if rules.get('mode') != 'always' or rules.get('approvals_required', 1) != 1 or rules.get('timeout_hours', 72) < 2:
        raise ValueError('Load test requires mode always, one approval and at least two hours before expiry')


def run(args):
    if args.journal.exists():
        raise ValueError('Journal exists. Reconcile its blob names and command receipts; do not start a second load run')
    if not 1 <= args.workers <= 16:
        raise ValueError('Approval workers must be 1 through 16')
    api, storage = clients(args)
    rules = yaml.safe_load(storage.get_blob_client('prompts', 'review.yaml').download_blob().readall())['review']
    validate_rules(rules)
    live = azure(Commands(120), {'AZURE_SUBSCRIPTION_ID': args.subscription}, [
        'functionapp', 'config', 'appsettings', 'list', '-g', args.resource_group, '-n', args.app,
        '--query', "[?name=='BUILD_COMMIT' || name=='HUMAN_REVIEW_ENABLED' || name=='RELEASE_CONTAINER'].{name:name,value:value}"])
    settings = {item['name']: item['value'] for item in live}
    if not settings.get('BUILD_COMMIT') or settings.get('HUMAN_REVIEW_ENABLED', '').lower() != 'true' or settings.get('RELEASE_CONTAINER', 'gold') != 'gold':
        raise ValueError('Load test requires a live BUILD_COMMIT, review enabled and release container gold')
    started = time.monotonic()
    run_id = 'load-' + uuid.uuid4().hex[:12]
    prefix = run_id + '/'
    names = [prefix + f'{run_id}-{index:03d}.pdf' for index in range(1, COUNT + 1)]
    report = {'run_id': run_id, 'utc': utc(), 'count': COUNT, 'state': 'reserved',
              'url': args.url, 'storage': args.storage, 'names': names, 'uploads': {}, 'approvals': {},
              'build_commit': settings['BUILD_COMMIT'], 'resource_group': args.resource_group, 'function_app': args.app}
    args.journal.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive reservation precedes every upload. A crash leaves enough names to reconcile.
    with args.journal.open('x', encoding='utf-8') as handle:
        json.dump(report, handle, indent=2)
    local = args.journal.parent / run_id
    lock = threading.Lock()
    try:
        for index, name in enumerate(names, 1):
            if time.monotonic() >= api.deadline:
                raise TimeoutError('Upload deadline elapsed')
            make_invoice(local, index, run_id)
            report['uploads'][name] = 'submitting'
            save(args.journal, report)
            with (local / Path(name).name).open('rb') as content:
                result = storage.get_blob_client('bronze', name).upload_blob(content, overwrite=False)
            report['uploads'][name] = {'etag': result['etag'], 'utc': utc()}
            if index % 25 == 0:
                print(f'Uploaded {index}/{COUNT}', flush=True)
            save(args.journal, report)
        attention = set()
        while True:
            listed = time.monotonic()
            records = run_records(api, prefix)
            report['last_list_seconds'] = time.monotonic() - listed
            check = coverage(records, names)
            attention.update(item['id'] for item in records if item['status'] == 'needs_attention')
            report.update(coverage=check, attention_count=len(attention), state='waiting')
            save(args.journal, report)
            if check['duplicates']:
                raise RuntimeError('Duplicate cases detected')
            if not check['missing'] and len(records) == COUNT and all(item['status'] == 'awaiting_review' for item in records):
                break
            if any(item['status'] in ('cancelled', 'expired', 'rejected', 'completed') for item in records):
                raise RuntimeError('A case reached an unexpected terminal state before approval')
            bounded_wait(api, 10)
        report.update(seconds_to_all_waiting=time.monotonic() - started, case_ids=[item['id'] for item in records])
        save(args.journal, report)
        approval_start = time.monotonic()

        def approve(record):
            identifier = record['id']
            with lock:
                report['approvals'][identifier] = {'state': 'submitting', 'utc': utc()}
                save(args.journal, report)
            client = ReviewClient(args.url, max(0.01, api.deadline - time.monotonic()))
            response = client.request('POST', f'reviews/{identifier}/decision',
                                      {'decision': 'approve', 'actor': 'synthetic-load-reviewer'})
            with lock:
                report['approvals'][identifier] = {'http_status': response.status_code, 'utc': utc()}
                save(args.journal, report)
            if response.status_code not in (202, 409, 503):
                raise RuntimeError('Approval returned HTTP ' + str(response.status_code))
            # A 503 may mean the acknowledgement was delayed. Poll state, never resend.

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(approve, record) for record in records]
            for future in as_completed(futures):
                future.result()
        while True:
            completed = run_records(api, prefix)
            attention.update(item['id'] for item in completed if item['status'] == 'needs_attention')
            report['attention_count'] = len(attention)
            save(args.journal, report)
            if len(completed) == COUNT and all(item['status'] == 'completed' for item in completed):
                break
            bounded_wait(api, 10)
        blobs = list(storage.get_container_client('gold').list_blobs(name_starts_with=prefix, include=['metadata']))
        released = [blob.metadata.get('case_id') for blob in blobs]
        if len(blobs) != COUNT or set(released) != set(report['case_ids']) or len(set(released)) != COUNT:
            raise RuntimeError('Gold count or case ID coverage differs from the 3,000 submitted documents')
        report.update(state='complete', gold_count=len(blobs), seconds_to_approve_all=time.monotonic() - approval_start,
                      total_seconds=time.monotonic() - started, finished_utc=utc())
        return 0
    except Exception as error:
        report.update(state='incomplete', error=type(error).__name__ + ': ' + str(error), finished_utc=utc())
        raise
    finally:
        save(args.journal, report)
        print(json.dumps({key: value for key, value in report.items() if key not in ('uploads', 'approvals', 'names', 'case_ids')}, indent=2))


if __name__ == '__main__':
    options = parser(__doc__)
    options.add_argument('--journal', type=Path, default=Path('eval-reports/load.json'))
    options.add_argument('--workers', type=int, default=8)
    options.add_argument('--app', required=True)
    options.add_argument('--resource-group', required=True)
    try:
        sys.exit(run(options.parse_args()))
    except Exception as error:
        print(f'Load test incomplete: {type(error).__name__}: {error}', file=sys.stderr)
        sys.exit(2)
